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

    JOB_CARD_SELECTORS = [
        "div.job-search-card",
        "li.jobs-search-results__list-item",
        "div.jobs-search-results-list__list-item",
        "li.scaffold-layout__list-item",
        "div[data-job-id]",
        "li[data-occludable-job-id]",
    ]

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
            await asyncio.sleep(3)

            await self._handle_auth_wall(page)
            await self._dismiss_modals(page)

            job_cards = await self._find_job_cards(page)

            if not job_cards:
                await self._dump_debug_info(page, query)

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

    async def _find_job_cards(self, page) -> list:
        for selector in self.JOB_CARD_SELECTORS:
            cards = await page.query_selector_all(selector)
            if cards:
                logger.debug(f"Found {len(cards)} cards with selector: {selector}")
                return cards
        return []

    async def _dump_debug_info(self, page, query: str) -> None:
        current_url = page.url
        logger.warning(f"LinkedIn: 0 jobs found for '{query}'")
        logger.warning(f"Current URL: {current_url}")

        title = await page.title()
        logger.warning(f"Page title: {title}")

        debug_selectors = [
            ("Auth wall", "div.authwall-join-form, section.auth-wall"),
            ("Sign in modal", "[data-test-modal-id='sign-in-modal'], div.sign-in-modal"),
            ("CAPTCHA", "iframe[src*='captcha'], div.captcha-container, #captcha"),
            ("Verify human", "[class*='verify'], [class*='challenge']"),
            ("No results", "div.jobs-search-no-results, p.no-results"),
            ("Job list container", "ul.jobs-search__results-list, div.jobs-search-results-list"),
        ]

        for name, selector in debug_selectors:
            elem = await page.query_selector(selector)
            if elem:
                logger.warning(f"Detected: {name} ({selector})")

        try:
            html_snippet = await page.evaluate("""
                () => {
                    const body = document.body;
                    if (!body) return 'No body element';
                    const text = body.innerText.substring(0, 2000);
                    return text;
                }
            """)
            logger.debug(f"Page text preview:\n{html_snippet}")
        except Exception as e:
            logger.debug(f"Could not get page text: {e}")

    async def _dismiss_modals(self, page) -> None:
        modal_close_selectors = [
            "button[data-tracking-control-name='public_jobs_contextual-sign-in-modal_modal_dismiss']",
            "button.modal__dismiss",
            "button[aria-label='Dismiss']",
            "button[data-test-modal-close-btn]",
            "icon[data-test-icon='close-medium']",
        ]

        for selector in modal_close_selectors:
            try:
                close_btn = await page.query_selector(selector)
                if close_btn:
                    await close_btn.click()
                    logger.debug(f"Dismissed modal with: {selector}")
                    await asyncio.sleep(0.5)
                    break
            except Exception:
                continue

    async def _handle_auth_wall(self, page) -> None:
        auth_selectors = [
            "div.authwall-join-form",
            "section.auth-wall",
            "div[data-test-id='auth-wall']",
        ]

        for selector in auth_selectors:
            auth_wall = await page.query_selector(selector)
            if auth_wall:
                logger.warning(f"LinkedIn auth wall detected ({selector})")
                await page.goto(
                    f"{self.BASE_URL}/jobs/search?position=1&pageNum=0",
                    wait_until="networkidle",
                )
                await asyncio.sleep(2)
                return

    async def _parse_job_card(self, card) -> JobPosting | None:
        try:
            data = await card.evaluate("""
                (el) => {
                    const getText = (selectors) => {
                        for (const sel of selectors) {
                            const elem = el.querySelector(sel);
                            if (elem && elem.innerText.trim()) {
                                return elem.innerText.trim();
                            }
                        }
                        return null;
                    };
                    
                    const getLink = () => {
                        const link = el.querySelector('a[href*="/jobs/view/"]') || 
                                     el.querySelector('a.job-card-container__link') ||
                                     el.querySelector('a.base-card__full-link') ||
                                     el.querySelector('a[href*="/jobs/"]');
                        return link ? link.href : null;
                    };
                    
                    const title = getText([
                        '.job-card-list__title', 
                        '.base-search-card__title',
                        'h3', 
                        'strong',
                        '[class*="title"]',
                        'a[href*="/jobs/view/"]'
                    ]);
                    
                    const company = getText([
                        '.job-card-container__primary-description',
                        '.base-search-card__subtitle',
                        '.job-card-container__company-name',
                        'h4',
                        '[class*="company"]',
                        '[class*="subtitle"]'
                    ]);
                    
                    const location = getText([
                        '.job-card-container__metadata-item',
                        '.job-search-card__location',
                        '[class*="location"]',
                        '[class*="metadata"]',
                        'li span'
                    ]);
                    
                    const jobId = el.getAttribute('data-job-id') || 
                                  el.getAttribute('data-occludable-job-id') ||
                                  el.getAttribute('data-entity-urn')?.match(/\\d+/)?.[0];
                    
                    return {
                        title: title,
                        company: company,
                        location: location,
                        url: getLink(),
                        jobId: jobId
                    };
                }
            """)
            
            if not data.get("title"):
                return None
                
            title = data["title"]
            company = data.get("company") or "Unknown"
            location = data.get("location") or ""
            url = data.get("url") or ""
            source_id = data.get("jobId") or self._extract_job_id(url)
            
            if not source_id and url:
                source_id = self._extract_job_id(url)
            if not source_id:
                return None
                
            if not url:
                url = f"{self.BASE_URL}/jobs/view/{source_id}"
                
            remote_type = "remote"
            if location:
                location_lower = location.lower()
                if "hybrid" in location_lower:
                    remote_type = "hybrid"
                elif "on-site" in location_lower or "onsite" in location_lower:
                    remote_type = "onsite"

            return JobPosting(
                source=self.name,
                source_id=source_id,
                title=title.strip(),
                company=company.strip(),
                location=location.strip(),
                remote_type=remote_type,
                url=url.split("?")[0] if url else "",
            )
            
        except Exception as e:
            logger.debug(f"Failed to parse card via JS: {e}")
            return None

    async def _query_first(self, parent, selectors: list[str]):
        for selector in selectors:
            try:
                elem = await parent.query_selector(selector)
                if elem:
                    return elem
            except Exception:
                continue
        return None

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
            await page.goto(url, wait_until="networkidle", timeout=30000)
            await asyncio.sleep(2)

            await self._dismiss_modals(page)

            title_selectors = ", ".join([
                "h1.top-card-layout__title",
                "h1.job-details-jobs-unified-top-card__job-title",
                "h1.t-24",
                "h1[class*='job-title']",
                "div.job-details-jobs-unified-top-card__job-title h1",
            ])
            company_selectors = ", ".join([
                "a.topcard__org-name-link",
                "div.job-details-jobs-unified-top-card__company-name a",
                "div.job-details-jobs-unified-top-card__company-name",
                "a[data-tracking-control-name='public_jobs_topcard-org-name']",
                "span.jobs-unified-top-card__company-name",
            ])
            location_selectors = ", ".join([
                "span.topcard__flavor--bullet",
                "span.job-details-jobs-unified-top-card__bullet",
                "span.jobs-unified-top-card__bullet",
                "span[class*='location']",
            ])

            title = await self._safe_get_text(title_selectors)
            company = await self._safe_get_text(company_selectors)
            location = await self._safe_get_text(location_selectors)

            description_selectors = ", ".join([
                "div.show-more-less-html__markup",
                "div.jobs-description__content",
                "div.jobs-box__html-content",
                "article.jobs-description__container",
                "div[class*='description__text']",
            ])
            description_elem = await page.query_selector(description_selectors)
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
        date_selectors = ", ".join([
            "span.posted-time-ago__text",
            "span.job-details-jobs-unified-top-card__posted-date",
            "span[class*='posted-date']",
            "span[class*='time-ago']",
        ])
        date_text = await self._safe_get_text(date_selectors)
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
