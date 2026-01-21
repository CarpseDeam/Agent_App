import asyncio
import sys
from pathlib import Path
from typing import Any

import psutil
import yaml
from loguru import logger
from playwright.async_api import async_playwright, Playwright, BrowserContext
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer

from src.contracts import UserProfile
from src.storage import JobDatabase
from src.sources import LinkedInSource, IndeedSource, HiringCafeSource, DiceSource, JobSource
from src.matching import SemanticMatcher
from src.matching.semantic_matcher import MatcherConfig
from src.generation import CoverLetterGenerator
from src.ui import JobAgentTray, QuickActionWindow


class JobHuntingAgent:
    def __init__(self, config_path: str = "config/settings.yaml"):
        self._config_path = Path(config_path)
        self._settings = self._load_settings()
        self._profile = UserProfile.from_yaml(Path("config/profile.yaml"))

        self._database: JobDatabase | None = None
        self._playwright: Playwright | None = None
        self._browser_context: BrowserContext | None = None
        self._sources: list[JobSource] = []
        self._matcher: SemanticMatcher | None = None
        self._generator: CoverLetterGenerator | None = None

        self._app: QApplication | None = None
        self._tray: JobAgentTray | None = None
        self._quick_action: QuickActionWindow | None = None

        self._is_running = False
        self._is_paused = False
        self._async_loop: asyncio.AbstractEventLoop | None = None
        self._search_task: asyncio.Task | None = None

    def _load_settings(self) -> dict[str, Any]:
        with open(self._config_path) as f:
            return yaml.safe_load(f)

    async def _initialize(self) -> None:
        db_path = Path(self._settings["database"]["path"])
        self._database = JobDatabase(db_path)
        await self._database.connect()

        self._playwright = await async_playwright().start()

        user_data_dir = self._settings["browser"]["user_data_dir"]
        channel = self._settings["browser"]["channel"]
        headless = self._settings["scraping"]["headless"]

        self._browser_context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            channel=channel,
            headless=headless,
            viewport={"width": 1280, "height": 800},
            accept_downloads=False,
        )

        self._sources = [
            LinkedInSource(self._browser_context),
            IndeedSource(self._browser_context),
            HiringCafeSource(self._browser_context),
            DiceSource(self._browser_context),
        ]

        matcher_config = MatcherConfig(
            claude_delay_seconds=self._settings["matching"]["claude_delay_seconds"]
        )
        self._matcher = SemanticMatcher(self._profile, matcher_config)
        self._generator = CoverLetterGenerator(self._profile)

        logger.info("Job Hunting Agent initialized")

    async def _cleanup(self) -> None:
        for source in self._sources:
            await source.close()

        if self._browser_context:
            await self._browser_context.close()

        if self._playwright:
            await self._playwright.stop()

        if self._database:
            await self._database.close()

        logger.info("Cleanup complete")

    async def run_search_cycle(self) -> None:
        if self._is_paused:
            logger.debug("Search cycle skipped - agent is paused")
            return

        logger.info("Starting search cycle")
        queries = self._settings["scraping"]["queries"]
        max_results = self._settings["scraping"]["max_results_per_query"]
        high_score_threshold = self._settings["matching"]["high_score_threshold"]
        min_score_threshold = self._settings["matching"]["minimum_score_threshold"]
        stagger_delay = self._settings["scraping"].get("stagger_delay_seconds", 30)
        page_load_delay = self._settings["scraping"].get("page_load_delay_seconds", 3)
        pages_per_search = self._settings["scraping"].get("pages_per_search", 1)
        results_per_page = max(1, max_results // max(1, pages_per_search))

        all_jobs = []

        for i, source in enumerate(self._sources):
            if i > 0:
                await asyncio.sleep(stagger_delay)

            for j, query in enumerate(queries):
                if j > 0:
                    await asyncio.sleep(page_load_delay)

                try:
                    logger.info(f"Searching {source.name} for '{query}'")
                    jobs = await source.search(query, results_per_page)
                    all_jobs.extend(jobs)
                    logger.info(f"Found {len(jobs)} jobs from {source.name} for '{query}'")
                except Exception as e:
                    logger.error(f"Search failed for {source.name}: {e}")

        new_jobs = []
        for job in all_jobs:
            exists = await self._database.exists_by_hash(job.content_hash)
            if not exists:
                saved = await self._database.save_job(job)
                if saved:
                    new_jobs.append(job)

        logger.info(f"Found {len(new_jobs)} new jobs out of {len(all_jobs)} total")

        for job in new_jobs:
            if self._is_paused:
                break

            try:
                logger.debug(f"Evaluating: {job.title} at {job.company}")
                match = await self._matcher.evaluate(job)
                await self._database.save_match(match)

                if match.score < min_score_threshold:
                    await self._database.mark_dismissed(job.id)
                    logger.debug(f"Auto-dismissed low score job: {match.score:.2f}")
                elif match.score >= high_score_threshold:
                    self._notify_high_score(job, match)
            except Exception as e:
                logger.error(f"Failed to evaluate job {job.id}: {e}")

        logger.info("Search cycle complete")

    def _notify_high_score(self, job, match) -> None:
        if not self._settings["notifications"]["enabled"]:
            return

        if self._tray:
            self._tray.show_notification(
                f"High Match: {match.score:.0%}",
                f"{job.title} at {job.company}",
                match.score,
            )

    def _run_async(self, coro) -> None:
        if self._async_loop and self._async_loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, self._async_loop)
        else:
            asyncio.run(coro)

    def _on_show_matches(self) -> None:
        if self._quick_action:
            self._quick_action.show()
            self._quick_action.raise_()
            self._quick_action.activateWindow()

    def _on_pause_resume(self) -> None:
        self._is_paused = not self._is_paused
        if self._tray:
            self._tray.set_paused(self._is_paused)
        logger.info(f"Agent {'paused' if self._is_paused else 'resumed'}")

    def _on_quit(self) -> None:
        logger.info("Quit requested")
        self._is_running = False
        if self._app:
            self._app.quit()

    async def _search_loop(self) -> None:
        interval = self._settings["scraping"]["interval_seconds"]

        while self._is_running:
            try:
                await self.run_search_cycle()
            except Exception as e:
                logger.error(f"Search cycle error: {e}")

            for _ in range(interval):
                if not self._is_running:
                    break
                await asyncio.sleep(1)

    async def start(self) -> None:
        if self._settings.get("performance", {}).get("cpu_throttle", True):
            try:
                p = psutil.Process()
                p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            except Exception:
                pass

        await self._initialize()
        self._is_running = True

        self._app = QApplication.instance() or QApplication(sys.argv)

        self._tray = JobAgentTray(
            on_show_matches=self._on_show_matches,
            on_pause_resume=self._on_pause_resume,
            on_quit=self._on_quit,
        )

        self._quick_action = QuickActionWindow(
            self._database,
            self._generator,
            self._run_async,
        )

        self._tray.show()

        self._async_loop = asyncio.get_event_loop()
        self._search_task = asyncio.create_task(self._search_loop())

        timer = QTimer()
        timer.timeout.connect(lambda: None)
        timer.start(100)

        try:
            while self._is_running:
                self._app.processEvents()
                await asyncio.sleep(0.05)
        finally:
            if self._search_task:
                self._search_task.cancel()
                try:
                    await self._search_task
                except asyncio.CancelledError:
                    pass

            await self._cleanup()

    def run(self) -> None:
        asyncio.run(self.start())
