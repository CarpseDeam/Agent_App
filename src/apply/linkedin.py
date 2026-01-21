from typing import TYPE_CHECKING

from loguru import logger
from playwright.async_api import TimeoutError as PlaywrightTimeout

from src.apply.base import ApplicationStatus, JobApplicator

if TYPE_CHECKING:
    from src.contracts import JobPosting, MatchResult


class LinkedInApplicator(JobApplicator):
    EASY_APPLY_BUTTON = 'button.jobs-apply-button[aria-label*="Easy Apply"]'
    MODAL_CONTAINER = 'div[data-test-modal-id="easy-apply-modal"]'
    NEXT_BUTTON = 'button[aria-label="Continue to next step"]'
    REVIEW_BUTTON = 'button[aria-label="Review your application"]'
    SUBMIT_BUTTON = 'button[aria-label="Submit application"]'
    DISMISS_BUTTON = 'button[aria-label="Dismiss"]'

    async def can_apply(self, job_url: str) -> bool:
        if "linkedin.com" not in job_url:
            return False

        try:
            await self.page.goto(job_url, wait_until="domcontentloaded")
            await self.page.wait_for_timeout(2000)

            easy_apply = await self.page.query_selector(self.EASY_APPLY_BUTTON)
            return easy_apply is not None
        except PlaywrightTimeout:
            logger.warning(f"Timeout checking Easy Apply for {job_url}")
            return False
        except Exception as e:
            logger.error(f"Error checking Easy Apply: {e}")
            return False

    async def fill_application(
        self, job: "JobPosting", match: "MatchResult"
    ) -> ApplicationStatus:
        logger.info(f"Starting LinkedIn application for {job.title} at {job.company}")

        try:
            await self._click_easy_apply()
            await self._wait_for_modal()

            while True:
                await self._fill_current_step()

                if await self._is_review_step():
                    logger.info("Reached review step - stopping for human review")
                    return ApplicationStatus.REVIEW

                if not await self._advance_to_next_step():
                    break

            return ApplicationStatus.REVIEW

        except PlaywrightTimeout as e:
            logger.error(f"Timeout during application: {e}")
            await self._try_dismiss_modal()
            return ApplicationStatus.FAILED
        except Exception as e:
            logger.error(f"Failed to fill application: {e}")
            await self._try_dismiss_modal()
            return ApplicationStatus.FAILED

    async def click_submit(self) -> bool:
        try:
            submit_btn = await self.page.wait_for_selector(
                self.SUBMIT_BUTTON, timeout=5000
            )
            if submit_btn:
                await submit_btn.click()
                await self.page.wait_for_timeout(2000)
                logger.info("Application submitted successfully")
                return True
        except PlaywrightTimeout:
            logger.error("Submit button not found")
        except Exception as e:
            logger.error(f"Failed to click submit: {e}")
        return False

    async def _click_easy_apply(self) -> None:
        logger.debug("Clicking Easy Apply button")
        btn = await self.page.wait_for_selector(self.EASY_APPLY_BUTTON, timeout=10000)
        await btn.click()
        await self.page.wait_for_timeout(1000)

    async def _wait_for_modal(self) -> None:
        logger.debug("Waiting for application modal")
        await self.page.wait_for_selector(self.MODAL_CONTAINER, timeout=10000)
        await self.page.wait_for_timeout(500)

    async def _fill_current_step(self) -> None:
        await self._fill_contact_fields()
        await self._fill_resume()
        await self._fill_common_questions()
        await self._fill_cover_letter()
        await self.page.wait_for_timeout(500)

    async def _fill_contact_fields(self) -> None:
        field_mappings = [
            ('input[id*="first-name"]', self.defaults.full_name.split()[0]),
            ('input[id*="last-name"]', self.defaults.full_name.split()[-1]),
            ('input[id*="email"]', self.defaults.email),
            ('input[id*="phone"]', self.defaults.phone),
            ('input[id*="city"]', self.defaults.location),
        ]

        for selector, value in field_mappings:
            await self._fill_field_if_empty(selector, value)

    async def _fill_field_if_empty(self, selector: str, value: str) -> None:
        try:
            field = await self.page.query_selector(selector)
            if field:
                current_value = await field.input_value()
                if not current_value.strip():
                    await field.fill(value)
                    logger.debug(f"Filled field {selector}")
        except Exception:
            pass

    async def _fill_resume(self) -> None:
        try:
            upload_input = await self.page.query_selector('input[type="file"]')
            if upload_input:
                await upload_input.set_input_files(self.defaults.resume_path)
                logger.debug("Uploaded resume")
        except Exception as e:
            logger.debug(f"Resume upload skipped: {e}")

    async def _fill_common_questions(self) -> None:
        await self._answer_work_authorization()
        await self._answer_sponsorship()
        await self._answer_years_experience()
        await self._answer_relocate()
        await self._answer_salary()

    async def _answer_work_authorization(self) -> None:
        patterns = ["authorized", "legally authorized", "work authorization"]
        await self._answer_yes_no_question(patterns, True)

    async def _answer_sponsorship(self) -> None:
        patterns = ["sponsorship", "sponsor", "visa"]
        answer = self.defaults.sponsorship_required
        await self._answer_yes_no_question(patterns, answer)

    async def _answer_years_experience(self) -> None:
        try:
            labels = await self.page.query_selector_all("label")
            for label in labels:
                text = (await label.inner_text()).lower()
                if "years" in text and "experience" in text:
                    label_for = await label.get_attribute("for")
                    if label_for:
                        input_field = await self.page.query_selector(f"#{label_for}")
                        if input_field:
                            tag = await input_field.evaluate("el => el.tagName")
                            if tag.lower() == "input":
                                await input_field.fill(str(self.defaults.years_experience))
                            elif tag.lower() == "select":
                                await self._select_years_option(input_field)
                            logger.debug("Filled years of experience")
                            return
        except Exception:
            pass

    async def _select_years_option(self, select_element) -> None:
        options = await select_element.query_selector_all("option")
        years = self.defaults.years_experience

        for option in options:
            value = await option.get_attribute("value")
            text = await option.inner_text()

            if str(years) in text or str(years) == value:
                await select_element.select_option(value=value)
                return

        if years >= 5 and options:
            last_value = await options[-1].get_attribute("value")
            await select_element.select_option(value=last_value)

    async def _answer_relocate(self) -> None:
        patterns = ["relocate", "relocation", "willing to move"]
        await self._answer_yes_no_question(patterns, self.defaults.willing_to_relocate)

    async def _answer_salary(self) -> None:
        try:
            labels = await self.page.query_selector_all("label")
            for label in labels:
                text = (await label.inner_text()).lower()
                if "salary" in text or "compensation" in text:
                    label_for = await label.get_attribute("for")
                    if label_for:
                        input_field = await self.page.query_selector(f"#{label_for}")
                        if input_field:
                            expected = self.defaults.salary_expectation_min
                            await input_field.fill(str(expected))
                            logger.debug("Filled salary expectation")
                            return
        except Exception:
            pass

    async def _answer_yes_no_question(
        self, patterns: list[str], answer: bool
    ) -> None:
        try:
            fieldsets = await self.page.query_selector_all("fieldset")

            for fieldset in fieldsets:
                legend = await fieldset.query_selector("legend")
                if not legend:
                    continue

                legend_text = (await legend.inner_text()).lower()

                if any(p in legend_text for p in patterns):
                    answer_text = "yes" if answer else "no"
                    radio = await fieldset.query_selector(
                        f'input[type="radio"][value*="{answer_text}" i]'
                    )
                    if not radio:
                        labels = await fieldset.query_selector_all("label")
                        for lbl in labels:
                            lbl_text = (await lbl.inner_text()).lower()
                            if answer_text in lbl_text:
                                await lbl.click()
                                logger.debug(f"Answered {patterns[0]}: {answer_text}")
                                return
                    else:
                        await radio.click()
                        logger.debug(f"Answered {patterns[0]}: {answer_text}")
                        return
        except Exception:
            pass

    async def _fill_cover_letter(self) -> None:
        try:
            textarea = await self.page.query_selector(
                'textarea[id*="cover"], textarea[name*="cover"]'
            )
            if textarea:
                current = await textarea.input_value()
                if not current.strip():
                    logger.debug("Cover letter field found but not auto-filling")
        except Exception:
            pass

    async def _is_review_step(self) -> bool:
        try:
            submit = await self.page.query_selector(self.SUBMIT_BUTTON)
            return submit is not None
        except Exception:
            return False

    async def _advance_to_next_step(self) -> bool:
        try:
            next_btn = await self.page.query_selector(self.NEXT_BUTTON)
            if next_btn:
                await next_btn.click()
                await self.page.wait_for_timeout(1000)
                return True

            review_btn = await self.page.query_selector(self.REVIEW_BUTTON)
            if review_btn:
                await review_btn.click()
                await self.page.wait_for_timeout(1000)
                return True

            return False
        except Exception:
            return False

    async def _try_dismiss_modal(self) -> None:
        try:
            dismiss = await self.page.query_selector(self.DISMISS_BUTTON)
            if dismiss:
                await dismiss.click()
        except Exception:
            pass
