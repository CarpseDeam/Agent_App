import json
from pathlib import Path

import aiosqlite
from loguru import logger

from src.contracts import JobPosting, MatchResult


class JobDatabase:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._connection: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = await aiosqlite.connect(self.db_path)
        await self._create_tables()
        logger.info(f"Connected to database: {self.db_path}")

    async def close(self) -> None:
        if self._connection:
            await self._connection.close()
            self._connection = None
            logger.info("Database connection closed")

    async def _create_tables(self) -> None:
        await self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                source_id TEXT NOT NULL,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                location TEXT,
                remote_type TEXT,
                description TEXT,
                requirements TEXT,
                salary_min INTEGER,
                salary_max INTEGER,
                url TEXT NOT NULL,
                posted_date TEXT,
                scraped_date TEXT NOT NULL,
                content_hash TEXT NOT NULL UNIQUE
            );

            CREATE TABLE IF NOT EXISTS matches (
                job_id TEXT PRIMARY KEY REFERENCES jobs(id),
                score REAL NOT NULL,
                reasoning TEXT,
                capability_matches TEXT,
                gaps TEXT,
                bridge_suggestions TEXT,
                reviewed INTEGER DEFAULT 0,
                applied INTEGER DEFAULT 0,
                dismissed INTEGER DEFAULT 0,
                freshness_score REAL DEFAULT 0.0,
                priority_score REAL DEFAULT 0.0,
                application_status TEXT DEFAULT 'not_applied',
                applied_date TEXT,
                follow_up_date TEXT,
                notes TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_jobs_hash ON jobs(content_hash);
            CREATE INDEX IF NOT EXISTS idx_matches_score ON matches(score DESC);
            CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs(source);
            CREATE INDEX IF NOT EXISTS idx_matches_reviewed ON matches(reviewed);
            CREATE INDEX IF NOT EXISTS idx_matches_priority ON matches(priority_score DESC);
            CREATE INDEX IF NOT EXISTS idx_matches_application_status ON matches(application_status);
        """)
        await self._connection.commit()

    async def exists_by_hash(self, content_hash: str) -> bool:
        async with self._connection.execute(
            "SELECT 1 FROM jobs WHERE content_hash = ?", (content_hash,)
        ) as cursor:
            return await cursor.fetchone() is not None

    async def save_job(self, job: JobPosting) -> bool:
        try:
            await self._connection.execute(
                """
                INSERT OR IGNORE INTO jobs
                (id, source, source_id, title, company, location, remote_type,
                 description, requirements, salary_min, salary_max, url,
                 posted_date, scraped_date, content_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.id,
                    job.source,
                    job.source_id,
                    job.title,
                    job.company,
                    job.location,
                    job.remote_type,
                    job.description,
                    json.dumps(job.requirements),
                    job.salary_min,
                    job.salary_max,
                    job.url,
                    job.posted_date.isoformat() if job.posted_date else None,
                    job.scraped_date.isoformat(),
                    job.content_hash,
                ),
            )
            await self._connection.commit()
            return True
        except Exception as e:
            logger.error(f"Failed to save job: {e}")
            return False

    async def save_match(self, match: MatchResult) -> bool:
        try:
            await self._connection.execute(
                """
                INSERT OR REPLACE INTO matches
                (job_id, score, reasoning, capability_matches, gaps,
                 bridge_suggestions, reviewed, applied, dismissed,
                 freshness_score, priority_score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match.job_id,
                    match.score,
                    match.reasoning,
                    json.dumps(match.capability_matches),
                    json.dumps(match.gaps),
                    json.dumps(match.bridge_suggestions),
                    int(match.reviewed),
                    int(match.applied),
                    int(match.dismissed),
                    match.freshness_score,
                    match.priority_score,
                ),
            )
            await self._connection.commit()
            return True
        except Exception as e:
            logger.error(f"Failed to save match: {e}")
            return False

    async def get_job(self, job_id: str) -> JobPosting | None:
        async with self._connection.execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return self._row_to_job(row)
        return None

    async def get_match(self, job_id: str) -> MatchResult | None:
        async with self._connection.execute(
            "SELECT * FROM matches WHERE job_id = ?", (job_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return self._row_to_match(row)
        return None

    async def get_top_matches(
        self, limit: int = 20, include_dismissed: bool = False
    ) -> list[tuple[JobPosting, MatchResult]]:
        query = """
            SELECT j.*, m.* FROM jobs j
            JOIN matches m ON j.id = m.job_id
            WHERE m.applied = 0
        """
        if not include_dismissed:
            query += " AND m.dismissed = 0"
        query += " ORDER BY m.score DESC LIMIT ?"

        results = []
        async with self._connection.execute(query, (limit,)) as cursor:
            async for row in cursor:
                job = self._row_to_job(row[:15])
                match = self._row_to_match(row[15:])
                results.append((job, match))
        return results

    async def get_unreviewed_matches(
        self, min_score: float = 0.0
    ) -> list[tuple[JobPosting, MatchResult]]:
        query = """
            SELECT j.*, m.* FROM jobs j
            JOIN matches m ON j.id = m.job_id
            WHERE m.reviewed = 0 AND m.dismissed = 0 AND m.score >= ?
            ORDER BY m.score DESC
        """
        results = []
        async with self._connection.execute(query, (min_score,)) as cursor:
            async for row in cursor:
                job = self._row_to_job(row[:15])
                match = self._row_to_match(row[15:])
                results.append((job, match))
        return results

    async def mark_reviewed(self, job_id: str) -> None:
        await self._connection.execute(
            "UPDATE matches SET reviewed = 1 WHERE job_id = ?", (job_id,)
        )
        await self._connection.commit()

    async def mark_applied(self, job_id: str) -> None:
        await self._connection.execute(
            "UPDATE matches SET applied = 1, reviewed = 1 WHERE job_id = ?", (job_id,)
        )
        await self._connection.commit()

    async def mark_dismissed(self, job_id: str) -> None:
        await self._connection.execute(
            "UPDATE matches SET dismissed = 1, reviewed = 1 WHERE job_id = ?", (job_id,)
        )
        await self._connection.commit()

    async def get_stats(self) -> dict:
        stats = {}
        async with self._connection.execute("SELECT COUNT(*) FROM jobs") as cursor:
            stats["total_jobs"] = (await cursor.fetchone())[0]
        async with self._connection.execute("SELECT COUNT(*) FROM matches") as cursor:
            stats["total_matches"] = (await cursor.fetchone())[0]
        async with self._connection.execute(
            "SELECT COUNT(*) FROM matches WHERE score >= 0.75"
        ) as cursor:
            stats["high_score_matches"] = (await cursor.fetchone())[0]
        async with self._connection.execute(
            "SELECT COUNT(*) FROM matches WHERE reviewed = 0"
        ) as cursor:
            stats["unreviewed"] = (await cursor.fetchone())[0]
        async with self._connection.execute(
            "SELECT COUNT(*) FROM matches WHERE applied = 1"
        ) as cursor:
            stats["applied"] = (await cursor.fetchone())[0]
        return stats

    async def get_prioritized_matches(
        self, limit: int = 20, include_dismissed: bool = False
    ) -> list[tuple[JobPosting, MatchResult]]:
        query = """
            SELECT j.*, m.* FROM jobs j
            JOIN matches m ON j.id = m.job_id
            WHERE m.applied = 0
        """
        if not include_dismissed:
            query += " AND m.dismissed = 0"
        query += " ORDER BY m.priority_score DESC LIMIT ?"

        results = []
        async with self._connection.execute(query, (limit,)) as cursor:
            async for row in cursor:
                job = self._row_to_job(row[:15])
                match = self._row_to_match(row[15:])
                results.append((job, match))
        return results

    async def get_fresh_high_priority(
        self, min_priority: float = 0.6, max_age_hours: int = 48
    ) -> list[tuple[JobPosting, MatchResult]]:
        from datetime import datetime, timedelta
        cutoff = (datetime.now() - timedelta(hours=max_age_hours)).isoformat()
        query = """
            SELECT j.*, m.* FROM jobs j
            JOIN matches m ON j.id = m.job_id
            WHERE m.applied = 0 AND m.dismissed = 0
            AND m.priority_score >= ?
            AND j.posted_date >= ?
            ORDER BY m.priority_score DESC
        """
        results = []
        async with self._connection.execute(query, (min_priority, cutoff)) as cursor:
            async for row in cursor:
                job = self._row_to_job(row[:15])
                match = self._row_to_match(row[15:])
                results.append((job, match))
        return results

    async def update_application_status(
        self, job_id: str, status: str, applied_date: str | None = None
    ) -> None:
        from datetime import datetime
        if applied_date is None and status == "submitted":
            applied_date = datetime.now().isoformat()
        await self._connection.execute(
            """
            UPDATE matches
            SET application_status = ?, applied_date = COALESCE(?, applied_date)
            WHERE job_id = ?
            """,
            (status, applied_date, job_id),
        )
        if status == "submitted":
            await self._connection.execute(
                "UPDATE matches SET applied = 1, reviewed = 1 WHERE job_id = ?",
                (job_id,),
            )
        await self._connection.commit()

    async def get_pending_follow_ups(self, days_since_applied: int = 5) -> list[tuple[JobPosting, MatchResult]]:
        from datetime import datetime, timedelta
        cutoff = (datetime.now() - timedelta(days=days_since_applied)).isoformat()
        query = """
            SELECT j.*, m.* FROM jobs j
            JOIN matches m ON j.id = m.job_id
            WHERE m.applied = 1
            AND m.application_status = 'submitted'
            AND m.applied_date <= ?
            ORDER BY m.applied_date ASC
        """
        results = []
        async with self._connection.execute(query, (cutoff,)) as cursor:
            async for row in cursor:
                job = self._row_to_job(row[:15])
                match = self._row_to_match(row[15:])
                results.append((job, match))
        return results

    async def get_application_stats(self) -> dict[str, int]:
        stats = {}
        query = """
            SELECT application_status, COUNT(*) as count
            FROM matches
            GROUP BY application_status
        """
        async with self._connection.execute(query) as cursor:
            async for row in cursor:
                stats[row[0] or "not_applied"] = row[1]
        return stats

    async def get_pending_jobs(self, limit: int = 50) -> list[JobPosting]:
        query = """
            SELECT j.* FROM jobs j
            LEFT JOIN matches m ON j.id = m.job_id
            WHERE m.job_id IS NULL
            ORDER BY j.scraped_date DESC
            LIMIT ?
        """
        results = []
        async with self._connection.execute(query, (limit,)) as cursor:
            async for row in cursor:
                results.append(self._row_to_job(row))
        return results

    async def get_jobs_and_matches(
        self, limit: int = 100, include_pending: bool = True, include_dismissed: bool = False
    ) -> list[tuple[JobPosting, MatchResult | None]]:
        results = []

        if include_pending:
            query = """
                SELECT j.*, m.* FROM jobs j
                LEFT JOIN matches m ON j.id = m.job_id
                WHERE (m.dismissed IS NULL OR m.dismissed = 0)
                AND (m.applied IS NULL OR m.applied = 0)
            """
            if not include_dismissed:
                query += " AND (m.dismissed IS NULL OR m.dismissed = 0)"
            query += " ORDER BY COALESCE(m.priority_score, 0) DESC LIMIT ?"
        else:
            query = """
                SELECT j.*, m.* FROM jobs j
                JOIN matches m ON j.id = m.job_id
                WHERE m.applied = 0
            """
            if not include_dismissed:
                query += " AND m.dismissed = 0"
            query += " ORDER BY m.priority_score DESC LIMIT ?"

        async with self._connection.execute(query, (limit,)) as cursor:
            async for row in cursor:
                job = self._row_to_job(row[:15])
                match_data = row[15:]
                if match_data[0] is not None:
                    match = self._row_to_match(match_data)
                else:
                    match = None
                results.append((job, match))

        return results

    def _row_to_job(self, row: tuple) -> JobPosting:
        from datetime import datetime

        posted_date = None
        if row[12]:
            posted_date = datetime.fromisoformat(row[12])

        return JobPosting(
            id=row[0],
            source=row[1],
            source_id=row[2],
            title=row[3],
            company=row[4],
            location=row[5] or "",
            remote_type=row[6] or "unknown",
            description=row[7] or "",
            requirements=json.loads(row[8]) if row[8] else [],
            salary_min=row[9],
            salary_max=row[10],
            url=row[11],
            posted_date=posted_date,
            scraped_date=datetime.fromisoformat(row[13]),
            content_hash=row[14],
        )

    def _row_to_match(self, row: tuple) -> MatchResult:
        return MatchResult(
            job_id=row[0],
            score=row[1],
            reasoning=row[2] or "",
            capability_matches=json.loads(row[3]) if row[3] else [],
            gaps=json.loads(row[4]) if row[4] else [],
            bridge_suggestions=json.loads(row[5]) if row[5] else [],
            reviewed=bool(row[6]),
            applied=bool(row[7]),
            dismissed=bool(row[8]),
            freshness_score=float(row[9]) if len(row) > 9 and row[9] else 0.0,
            priority_score=float(row[10]) if len(row) > 10 and row[10] else 0.0,
        )
