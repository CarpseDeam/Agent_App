import asyncio
import re
from datetime import datetime
from urllib.parse import quote_plus

from loguru import logger

from src.contracts import JobPosting
from .base import JobSource


class DiceSource(JobSource):
    BASE_URL = "https://www.dice.com"

    @property
    def name(self) -> str:
        return "dice"

    async def search(self, query: str, max_results: int = 25) -> list[JobPosting]:
        jobs = []
        page = await self._get_page()

        search_url = (
            f"{self.BASE_URL}/jobs?q={quote_plus(query)}"
            f"&filters.isRemote=true&page=1&pageSize={max_results}&sort=date"
        )
        logger.info(f"Dice: Searching for '{query}'")

        try:
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3)

            await self._wait_for_results(page)

            job_cards = await page.query_selector_all(
                "dhi-search-card, div.card-container, div[data-testid='search-card']"
            )

            for card in job_cards[:max_results]:
                try:
                    job = await self._parse_job_card(card)
                    if job:
                        jobs.append(job)
                except Exception as e:
                    logger.debug(f"Failed to parse Dice job card: {e}")
                    continue

            logger.info(f"Dice: Found {len(jobs)} jobs for '{query}'")

        except Exception as e:
            logger.error(f"Dice search failed: {e}")

        return jobs

    async def _wait_for_results(self, page) -> None:
        try:
            await page.wait_for_selector(
                "dhi-search-card, div.card-container",
                timeout=10000,
            )
        except Exception:
            pass

    async def _parse_job_card(self, card) -> JobPosting | None:
        title_elem = await card.query_selector(
            "a.card-title-link, h5 a, a[data-testid='job-title']"
        )
        company_elem = await card.query_selector(
            "a.company-name-link, span.company-name, [data-testid='company-name']"
        )
        location_elem = await card.query_selector(
            "span.location, div.location-text, [data-testid='location']"
        )

        if not title_elem:
            return None

        title = await title_elem.inner_text()
        url = await title_elem.get_attribute("href") or ""
        company = await company_elem.inner_text() if company_elem else "Unknown"
        location = await location_elem.inner_text() if location_elem else ""

        if url and not url.startswith("http"):
            url = f"{self.BASE_URL}{url}"

        source_id = self._extract_job_id(url)
        if not source_id:
            return None

        remote_type = self._determine_remote_type(location + " " + title)

        salary_elem = await card.query_selector(
            "span.salary, span[data-testid='salary']"
        )
        salary_text = await salary_elem.inner_text() if salary_elem else ""
        salary_min, salary_max = self._parse_salary(salary_text)

        return JobPosting(
            source=self.name,
            source_id=source_id,
            title=title.strip(),
            company=company.strip(),
            location=location.strip(),
            remote_type=remote_type,
            salary_min=salary_min,
            salary_max=salary_max,
            url=url.split("?")[0] if "?" in url else url,
        )

    def _extract_job_id(self, url: str) -> str:
        match = re.search(r"/job-detail/([a-zA-Z0-9-]+)", url)
        if match:
            return match.group(1)
        match = re.search(r"id=([a-zA-Z0-9-]+)", url)
        if match:
            return match.group(1)
        return ""

    async def get_job_details(self, job_id: str) -> JobPosting | None:
        page = await self._get_page()
        url = f"{self.BASE_URL}/job-detail/{job_id}"

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)

            title = await self._safe_get_text(
                "h1.jobTitle, h1[data-testid='job-title'], h1"
            )
            company = await self._safe_get_text(
                "a.companyName, a[data-testid='company-name'], span.companyName"
            )
            location = await self._safe_get_text(
                "li.location, span.location, [data-testid='location']"
            )

            description_elem = await page.query_selector(
                "div.job-description, div[data-testid='job-description'], div#jobDescription"
            )
            description = ""
            if description_elem:
                description = await description_elem.inner_text()

            requirements = self._extract_requirements(description)

            skills = await self._extract_skills(page)
            if skills:
                requirements = list(set(requirements + skills))

            salary_elem = await page.query_selector(
                "li.salary, span.salary-range, [data-testid='salary']"
            )
            salary_text = await salary_elem.inner_text() if salary_elem else ""
            salary_min, salary_max = self._parse_salary(salary_text)

            remote_type = self._determine_remote_type(location + " " + description)

            posted_date = await self._extract_posted_date(page)

            return JobPosting(
                source=self.name,
                source_id=job_id,
                title=title,
                company=company,
                location=location,
                remote_type=remote_type,
                description=description,
                requirements=requirements,
                salary_min=salary_min,
                salary_max=salary_max,
                url=url,
                posted_date=posted_date,
            )

        except Exception as e:
            logger.error(f"Failed to get Dice job details for {job_id}: {e}")
            return None

    async def _extract_skills(self, page) -> list[str]:
        skills = []
        skill_elements = await page.query_selector_all(
            "span.skill-badge, div.skills span, [data-testid='skill-tag']"
        )
        for elem in skill_elements[:20]:
            try:
                skill = await elem.inner_text()
                if skill:
                    skills.append(skill.strip())
            except Exception:
                continue
        return skills

    async def _extract_posted_date(self, page) -> datetime | None:
        date_text = await self._safe_get_text(
            "span.posted-date, li.posted, [data-testid='posted-date']"
        )
        if not date_text:
            return None

        date_text = date_text.lower().replace("posted", "").strip()
        now = datetime.now()

        if "today" in date_text or "just" in date_text:
            return now
        elif "hour" in date_text:
            match = re.search(r"(\d+)", date_text)
            if match:
                hours = int(match.group(1))
                return now.replace(hour=max(0, now.hour - hours))
        elif "day" in date_text:
            match = re.search(r"(\d+)", date_text)
            if match:
                days = int(match.group(1))
                return now.replace(day=max(1, now.day - days))
        elif "week" in date_text:
            match = re.search(r"(\d+)", date_text)
            if match:
                weeks = int(match.group(1))
                return now.replace(day=max(1, now.day - (weeks * 7)))

        return None

    def _extract_requirements(self, description: str) -> list[str]:
        requirements = []
        lines = description.split("\n")

        in_requirements_section = False
        for line in lines:
            line = line.strip()
            lower_line = line.lower()

            if any(
                keyword in lower_line
                for keyword in [
                    "requirements",
                    "qualifications",
                    "skills",
                    "experience required",
                ]
            ):
                in_requirements_section = True
                continue

            if in_requirements_section:
                if line.startswith(("-", "*", "+")):
                    requirements.append(line.lstrip("-*+ "))
                elif any(
                    keyword in lower_line
                    for keyword in [
                        "responsibilities",
                        "duties",
                        "benefits",
                        "about",
                    ]
                ):
                    in_requirements_section = False

        return requirements[:15]
