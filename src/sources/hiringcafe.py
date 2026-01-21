import asyncio
import re
from datetime import datetime
from urllib.parse import quote_plus

from loguru import logger

from src.contracts import JobPosting
from .base import JobSource


class HiringCafeSource(JobSource):
    BASE_URL = "https://hiring.cafe"

    @property
    def name(self) -> str:
        return "hiringcafe"

    async def search(self, query: str, max_results: int = 25) -> list[JobPosting]:
        jobs = []
        page = await self._get_page()

        search_url = f"{self.BASE_URL}/jobs?q={quote_plus(query)}&remote=true"
        logger.info(f"HiringCafe: Searching for '{query}'")

        try:
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3)

            job_cards = await page.query_selector_all(
                "div[data-job-id], article.job-card, div.job-listing"
            )

            for card in job_cards[:max_results]:
                try:
                    job = await self._parse_job_card(card, page)
                    if job:
                        jobs.append(job)
                except Exception as e:
                    logger.debug(f"Failed to parse HiringCafe job card: {e}")
                    continue

            logger.info(f"HiringCafe: Found {len(jobs)} jobs for '{query}'")

        except Exception as e:
            logger.error(f"HiringCafe search failed: {e}")

        return jobs

    async def _parse_job_card(self, card, page) -> JobPosting | None:
        job_id = await card.get_attribute("data-job-id")

        title_elem = await card.query_selector(
            "h3, h2, a.job-title, [data-testid='job-title']"
        )
        company_elem = await card.query_selector(
            "span.company, div.company-name, [data-testid='company-name']"
        )
        location_elem = await card.query_selector(
            "span.location, div.job-location, [data-testid='location']"
        )
        link_elem = await card.query_selector("a[href*='/job/'], a.job-link")

        if not title_elem:
            return None

        title = await title_elem.inner_text()
        company = await company_elem.inner_text() if company_elem else "Unknown"
        location = await location_elem.inner_text() if location_elem else ""

        url = ""
        if link_elem:
            url = await link_elem.get_attribute("href") or ""
            if url and not url.startswith("http"):
                url = f"{self.BASE_URL}{url}"

        if not job_id:
            job_id = self._extract_job_id(url)

        if not job_id:
            return None

        remote_type = self._determine_remote_type(location + " " + title)

        return JobPosting(
            source=self.name,
            source_id=job_id,
            title=title.strip(),
            company=company.strip(),
            location=location.strip(),
            remote_type=remote_type,
            url=url,
        )

    def _extract_job_id(self, url: str) -> str:
        match = re.search(r"/job/([a-zA-Z0-9_-]+)", url)
        if match:
            return match.group(1)
        match = re.search(r"id=([a-zA-Z0-9_-]+)", url)
        if match:
            return match.group(1)
        return ""

    async def get_job_details(self, job_id: str) -> JobPosting | None:
        page = await self._get_page()
        url = f"{self.BASE_URL}/job/{job_id}"

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)

            title = await self._safe_get_text(
                "h1.job-title, h1[data-testid='job-title'], h1"
            )
            company = await self._safe_get_text(
                "a.company-link, span.company-name, [data-testid='company-name']"
            )
            location = await self._safe_get_text(
                "span.location, div.job-location, [data-testid='location']"
            )

            description_elem = await page.query_selector(
                "div.job-description, div[data-testid='job-description'], article"
            )
            description = ""
            if description_elem:
                description = await description_elem.inner_text()

            requirements = self._extract_requirements(description)

            salary_elem = await page.query_selector(
                "span.salary, div.compensation, [data-testid='salary']"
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
            logger.error(f"Failed to get HiringCafe job details for {job_id}: {e}")
            return None

    async def _extract_posted_date(self, page) -> datetime | None:
        date_text = await self._safe_get_text(
            "span.posted-date, time, [data-testid='posted-date']"
        )
        if not date_text:
            return None

        date_text = date_text.lower()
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
                    "what we're looking for",
                    "skills",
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
                        "what you'll do",
                        "benefits",
                        "perks",
                    ]
                ):
                    in_requirements_section = False

        return requirements[:15]
