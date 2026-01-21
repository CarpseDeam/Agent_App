from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from uuid import uuid4


@dataclass(slots=True)
class JobPosting:
    source: str
    source_id: str
    title: str
    company: str
    url: str
    id: str = field(default_factory=lambda: str(uuid4()))
    location: str = ""
    remote_type: str = "unknown"
    description: str = ""
    requirements: list[str] = field(default_factory=list)
    salary_min: int | None = None
    salary_max: int | None = None
    posted_date: datetime | None = None
    scraped_date: datetime = field(default_factory=datetime.now)
    content_hash: str = ""

    def __post_init__(self):
        if not self.content_hash:
            self.content_hash = self._compute_hash()

    def _compute_hash(self) -> str:
        content = f"{self.title}|{self.company}|{self.description}"
        return sha256(content.encode()).hexdigest()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "source": self.source,
            "source_id": self.source_id,
            "title": self.title,
            "company": self.company,
            "location": self.location,
            "remote_type": self.remote_type,
            "description": self.description,
            "requirements": self.requirements,
            "salary_min": self.salary_min,
            "salary_max": self.salary_max,
            "url": self.url,
            "posted_date": self.posted_date.isoformat() if self.posted_date else None,
            "scraped_date": self.scraped_date.isoformat(),
            "content_hash": self.content_hash,
        }

    def freshness_score(self) -> float:
        if not self.posted_date:
            return 0.0
        age = datetime.now() - self.posted_date
        hours = age.total_seconds() / 3600
        if hours < 24:
            return 1.0
        elif hours < 48:
            return 0.8
        elif hours < 72:
            return 0.5
        elif hours < 168:
            return 0.2
        return 0.0

    def priority_score(self, match_score: float) -> float:
        return match_score * 0.6 + self.freshness_score() * 0.4

    @classmethod
    def from_dict(cls, data: dict) -> "JobPosting":
        posted_date = None
        if data.get("posted_date"):
            posted_date = datetime.fromisoformat(data["posted_date"])

        scraped_date = datetime.now()
        if data.get("scraped_date"):
            scraped_date = datetime.fromisoformat(data["scraped_date"])

        return cls(
            id=data.get("id", str(uuid4())),
            source=data["source"],
            source_id=data["source_id"],
            title=data["title"],
            company=data["company"],
            location=data.get("location", ""),
            remote_type=data.get("remote_type", "unknown"),
            description=data.get("description", ""),
            requirements=data.get("requirements", []),
            salary_min=data.get("salary_min"),
            salary_max=data.get("salary_max"),
            url=data["url"],
            posted_date=posted_date,
            scraped_date=scraped_date,
            content_hash=data.get("content_hash", ""),
        )
