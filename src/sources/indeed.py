import asyncio
import re
from datetime import datetime
from urllib.parse import quote_plus

from loguru import logger

from src.contracts import JobPosting
from .base import JobSource


class IndeedSource(JobSource):
    BASE_URL = "https://www.indeed.com"

    @property
    def name(self) -> str:
        return "indeed"

    async def search(self, query: str, max_results: int = 25) -> list[JobPosting]:
        jobs = []
        page = await self._get_page()

        search_url = f"{self.BASE_URL}/jobs?q={quote_plus(query)}&sc=0kf%3Aattr%28DSQF7%29%3B&sort=date"
        logger.info(f"Indeed: Searching for '{query}'")

        try:
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)

            await self._dismiss_popups(page)

            job_cards = await page.query_selector_all(
                "div.job_seen_beacon, div.jobsearch-ResultsList > div"
            )

            for card in job_cards[:max_results]:
                try:
                    job = await self._parse_job_card(card)
                    if job:
                        jobs.append(job)
                except Exception as e:
                    logger.debug(f"Failed to parse Indeed job card: {e}")
                    continue

            logger.info(f"Indeed: Found {len(jobs)} jobs for '{query}'")

        except Exception as e:
            logger.error(f"Indeed search failed: {e}")

        return jobs

    async def _dismiss_popups(self, page) -> None:
        try:
            close_button = await page.query_selector(
                "button.icl-CloseButton, button[aria-label='close']"
            )
            if close_button:
                await close_button.click()
                await asyncio.sleep(0.5)
        except Exception:
            pass

    async def _parse_job_card(self, card) -> JobPosting | None:
        title_elem = await card.query_selector(
            "h2.jobTitle a, a.jcs-JobTitle"
        )
        company_elem = await card.query_selector(
            "span.companyName, span[data-testid='company-name']"
        )
        location_elem = await card.query_selector(
            "div.companyLocation, div[data-testid='text-location']"
        )
        salary_elem = await card.query_selector(
            "div.salary-snippet-container, div.metadata.salary-snippet-container"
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

        salary_text = await salary_elem.inner_text() if salary_elem else ""
        salary_min, salary_max = self._parse_salary(salary_text)

        remote_type = self._determine_remote_type(location + " " + title)

        return JobPosting(
            source=self.name,
            source_id=source_id,
            title=title.strip(),
            company=company.strip(),
            location=location.strip(),
            remote_type=remote_type,
            salary_min=salary_min,
            salary_max=salary_max,
            url=url.split("&")[0] if "&" in url else url,
        )

    def _extract_job_id(self, url: str) -> str:
        match = re.search(r"jk=([a-f0-9]+)", url)
        if match:
            return match.group(1)
        match = re.search(r"/viewjob\?.*?jk=([a-f0-9]+)", url)
        if match:
            return match.group(1)
        return ""

    async def get_job_details(self, job_id: str) -> JobPosting | None:
        page = await self._get_page()
        url = f"{self.BASE_URL}/viewjob?jk={job_id}"

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)

            await self._dismiss_popups(page)

            title = await self._safe_get_text(
                "h1.jobsearch-JobInfoHeader-title, h1[data-testid='jobsearch-JobInfoHeader-title']"
            )
            company = await self._safe_get_text(
                "div.jobsearch-InlineCompanyRating-companyHeader a, span[data-testid='inlineHeader-companyName']"
            )
            location = await self._safe_get_text(
                "div.jobsearch-JobInfoHeader-subtitle div, div[data-testid='inlineHeader-companyLocation']"
            )

            description_elem = await page.query_selector(
                "div#jobDescriptionText, div.jobsearch-jobDescriptionText"
            )
            description = ""
            if description_elem:
                description = await description_elem.inner_text()

            requirements = self._extract_requirements(description)

            salary_elem = await page.query_selector(
                "div#salaryInfoAndJobType, span.icl-u-xs-mr--xs"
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
            logger.error(f"Failed to get Indeed job details for {job_id}: {e}")
            return None

    async def _extract_posted_date(self, page) -> datetime | None:
        date_text = await self._safe_get_text(
            "span.date, span[data-testid='myJobsStateDate']"
        )
        if not date_text:
            return None

        date_text = date_text.lower().replace("posted", "").strip()
        now = datetime.now()

        if "just posted" in date_text or "today" in date_text:
            return now
        elif "hour" in date_text:
            hours = int(re.search(r"(\d+)", date_text).group(1))
            return now.replace(hour=max(0, now.hour - hours))
        elif "day" in date_text:
            days = int(re.search(r"(\d+)", date_text).group(1))
            return now.replace(day=max(1, now.day - days))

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
                    "what you need",
                    "must have",
                    "required skills",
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
                        "about us",
                        "nice to have",
                    ]
                ):
                    in_requirements_section = False

        return requirements[:15]
