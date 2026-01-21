from abc import ABC, abstractmethod

from playwright.async_api import BrowserContext
from loguru import logger

from src.contracts import JobPosting


class JobSource(ABC):
    def __init__(self, context: BrowserContext):
        self.context = context
        self._page = None

    @property
    @abstractmethod
    def name(self) -> str:
        pass

    @abstractmethod
    async def search(self, query: str, max_results: int = 25) -> list[JobPosting]:
        pass

    @abstractmethod
    async def get_job_details(self, job_id: str) -> JobPosting | None:
        pass

    async def _get_page(self):
        if self._page is None or self._page.is_closed():
            self._page = await self.context.new_page()
        return self._page

    async def _safe_get_text(self, selector: str, default: str = "") -> str:
        try:
            page = await self._get_page()
            element = await page.query_selector(selector)
            if element:
                return (await element.inner_text()).strip()
        except Exception as e:
            logger.debug(f"Could not get text for {selector}: {e}")
        return default

    async def _safe_get_attribute(
        self, selector: str, attribute: str, default: str = ""
    ) -> str:
        try:
            page = await self._get_page()
            element = await page.query_selector(selector)
            if element:
                value = await element.get_attribute(attribute)
                return value.strip() if value else default
        except Exception as e:
            logger.debug(f"Could not get attribute {attribute} for {selector}: {e}")
        return default

    async def _wait_and_click(self, selector: str, timeout: int = 5000) -> bool:
        try:
            page = await self._get_page()
            await page.wait_for_selector(selector, timeout=timeout)
            await page.click(selector)
            return True
        except Exception as e:
            logger.debug(f"Could not click {selector}: {e}")
            return False

    async def close(self) -> None:
        if self._page and not self._page.is_closed():
            await self._page.close()
            self._page = None

    def _parse_salary(self, salary_text: str) -> tuple[int | None, int | None]:
        import re

        if not salary_text:
            return None, None

        salary_text = salary_text.lower().replace(",", "").replace("$", "")
        numbers = re.findall(r"\d+(?:\.\d+)?", salary_text)

        if not numbers:
            return None, None

        multiplier = 1
        if "k" in salary_text:
            multiplier = 1000

        values = [int(float(n) * multiplier) for n in numbers[:2]]

        if len(values) == 1:
            return values[0], values[0]
        return min(values), max(values)

    def _determine_remote_type(self, text: str) -> str:
        text = text.lower()
        if "remote" in text and "hybrid" not in text:
            return "remote"
        elif "hybrid" in text:
            return "hybrid"
        elif "on-site" in text or "onsite" in text or "in-office" in text:
            return "onsite"
        return "unknown"
