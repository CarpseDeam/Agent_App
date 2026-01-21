from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.async_api import Page

    from src.contracts import JobPosting, MatchResult
    from src.generation import CoverLetterGenerator


@dataclass(slots=True)
class ApplicationDefaults:
    full_name: str
    email: str
    phone: str
    location: str
    linkedin_url: str
    github_url: str
    website_url: str
    resume_path: str
    work_authorization: str
    sponsorship_required: bool
    salary_expectation_min: int
    salary_expectation_max: int
    years_experience: int
    willing_to_relocate: bool
    notice_period: str


class ApplicationStatus(Enum):
    READY = "ready"
    FILLING = "filling"
    REVIEW = "review"
    SUBMITTED = "submitted"
    FAILED = "failed"


class JobApplicator(ABC):
    def __init__(
        self,
        page: "Page",
        defaults: ApplicationDefaults,
        cover_letter_generator: "CoverLetterGenerator",
    ):
        self.page = page
        self.defaults = defaults
        self.cover_letter_gen = cover_letter_generator

    @abstractmethod
    async def can_apply(self, job_url: str) -> bool:
        ...

    @abstractmethod
    async def fill_application(
        self, job: "JobPosting", match: "MatchResult"
    ) -> ApplicationStatus:
        ...

    @abstractmethod
    async def click_submit(self) -> bool:
        ...
