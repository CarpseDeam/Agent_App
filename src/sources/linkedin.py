import asyncio
import re
from datetime import datetime
from urllib.parse import quote_plus

from loguru import logger

from src.contracts import JobPosting
from .base import JobSource


class LinkedInSource(JobSource):
    BASE_URL = "https://www.linkedin.com"
    JOBS_URL = f"{BASE_URL}/jobs/search"

    @property
    def name(self) -> str:
        return "linkedin"

    async def search(self, query: str, max_results: int = 25) -> list[JobPosting]:
        jobs = []
        page = await self._get_page()

        search_url = f"{self.JOBS_URL}?keywords={quote_plus(query)}&f_WT=2&sortBy=DD"
        logger.info(f"LinkedIn: Searching for '{query}'")

        try:
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)

            await self._handle_auth_wall(page)

            job_cards = await page.query_selector_all(
                "div.job-search-card, li.jobs-search-results__list-item"
            )

            for card in job_cards[:max_results]:
                try:
                    job = await self._parse_job_card(card)
                    if job:
                        jobs.append(job)
                except Exception as e:
                    logger.debug(f"Failed to parse job card: {e}")
                    continue

            logger.info(f"LinkedIn: Found {len(jobs)} jobs for '{query}'")

        except Exception as e:
            logger.error(f"LinkedIn search failed: {e}")

        return jobs

    async def _handle_auth_wall(self, page) -> None:
        auth_wall = await page.query_selector("div.authwall-join-form")
        if auth_wall:
            logger.warning("LinkedIn auth wall detected, attempting to bypass")
            await page.goto(
                f"{self.BASE_URL}/jobs/search?position=1&pageNum=0",
                wait_until="domcontentloaded",
            )
            await asyncio.sleep(2)

    async def _parse_job_card(self, card) -> JobPosting | None:
        title_elem = await card.query_selector(
            "h3.base-search-card__title, a.job-card-list__title"
        )
        company_elem = await card.query_selector(
            "h4.base-search-card__subtitle, span.job-card-container__primary-description"
        )
        location_elem = await card.query_selector(
            "span.job-search-card__location, li.job-card-container__metadata-item"
        )
        link_elem = await card.query_selector(
            "a.base-card__full-link, a.job-card-list__title"
        )

        if not title_elem or not link_elem:
            return None

        title = await title_elem.inner_text()
        company = await company_elem.inner_text() if company_elem else "Unknown"
        location = await location_elem.inner_text() if location_elem else ""
        url = await link_elem.get_attribute("href") or ""

        source_id = self._extract_job_id(url)
        if not source_id:
            return None

        remote_type = self._determine_remote_type(location + " " + title)

        return JobPosting(
            source=self.name,
            source_id=source_id,
            title=title.strip(),
            company=company.strip(),
            location=location.strip(),
            remote_type=remote_type,
            url=url.split("?")[0],
        )

    def _extract_job_id(self, url: str) -> str:
        match = re.search(r"/jobs/view/(\d+)", url)
        if match:
            return match.group(1)
        match = re.search(r"currentJobId=(\d+)", url)
        if match:
            return match.group(1)
        return ""

    async def get_job_details(self, job_id: str) -> JobPosting | None:
        page = await self._get_page()
        url = f"{self.BASE_URL}/jobs/view/{job_id}"

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)

            title = await self._safe_get_text(
                "h1.top-card-layout__title, h1.job-details-jobs-unified-top-card__job-title"
            )
            company = await self._safe_get_text(
                "a.topcard__org-name-link, div.job-details-jobs-unified-top-card__company-name"
            )
            location = await self._safe_get_text(
                "span.topcard__flavor--bullet, span.job-details-jobs-unified-top-card__bullet"
            )

            description_elem = await page.query_selector(
                "div.show-more-less-html__markup, div.jobs-description__content"
            )
            description = ""
            if description_elem:
                description = await description_elem.inner_text()

            requirements = self._extract_requirements(description)
            salary_min, salary_max = self._extract_salary_from_description(description)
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
            logger.error(f"Failed to get LinkedIn job details for {job_id}: {e}")
            return None

    async def _extract_posted_date(self, page) -> datetime | None:
        date_text = await self._safe_get_text(
            "span.posted-time-ago__text, span.job-details-jobs-unified-top-card__posted-date"
        )
        if not date_text:
            return None

        date_text = date_text.lower()
        now = datetime.now()

        if "hour" in date_text:
            hours = int(re.search(r"(\d+)", date_text).group(1))
            return now.replace(hour=now.hour - hours)
        elif "day" in date_text:
            days = int(re.search(r"(\d+)", date_text).group(1))
            return now.replace(day=now.day - days)
        elif "week" in date_text:
            weeks = int(re.search(r"(\d+)", date_text).group(1))
            return now.replace(day=now.day - (weeks * 7))
        elif "month" in date_text:
            months = int(re.search(r"(\d+)", date_text).group(1))
            return now.replace(month=now.month - months)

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
                for keyword in ["requirements", "qualifications", "what you need", "must have"]
            ):
                in_requirements_section = True
                continue

            if in_requirements_section:
                if line.startswith(("-", "*", "+")):
                    requirements.append(line.lstrip("-*+ "))
                elif any(
                    keyword in lower_line
                    for keyword in ["responsibilities", "what you'll do", "benefits", "about us"]
                ):
                    in_requirements_section = False

        return requirements[:15]

    def _extract_salary_from_description(
        self, description: str
    ) -> tuple[int | None, int | None]:
        salary_patterns = [
            r"\$[\d,]+(?:k)?\s*[-to]+\s*\$[\d,]+(?:k)?",
            r"\$[\d,]+(?:k)?(?:\s*per\s*(?:year|annum|hr|hour))?",
            r"[\d,]+(?:k)?\s*[-to]+\s*[\d,]+(?:k)?\s*(?:usd|USD)",
        ]

        for pattern in salary_patterns:
            match = re.search(pattern, description, re.IGNORECASE)
            if match:
                return self._parse_salary(match.group())

        return None, None
