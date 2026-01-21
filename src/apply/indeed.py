from typing import TYPE_CHECKING

from loguru import logger
from playwright.async_api import TimeoutError as PlaywrightTimeout

from src.apply.base import ApplicationStatus, JobApplicator

if TYPE_CHECKING:
    from src.contracts import JobPosting, MatchResult


class IndeedApplicator(JobApplicator):
    APPLY_BUTTON = 'button[id*="apply"], button[class*="apply"], a[class*="apply"]'
    CONTINUE_BUTTON = 'button[data-testid="continue-button"], button[type="submit"]'
    SUBMIT_BUTTON = 'button[data-testid="submit-button"], button[type="submit"]'

    async def can_apply(self, job_url: str) -> bool:
        if "indeed.com" not in job_url:
            return False

        try:
            await self.page.goto(job_url, wait_until="domcontentloaded")
            await self.page.wait_for_timeout(2000)

            apply_btn = await self.page.query_selector(self.APPLY_BUTTON)
            return apply_btn is not None
        except PlaywrightTimeout:
            logger.warning(f"Timeout checking apply button for {job_url}")
            return False
        except Exception as e:
            logger.error(f"Error checking Indeed apply: {e}")
            return False

    async def fill_application(
        self, job: "JobPosting", match: "MatchResult"
    ) -> ApplicationStatus:
        logger.info(f"Starting Indeed application for {job.title} at {job.company}")

        try:
            await self._click_apply()
            await self.page.wait_for_timeout(2000)

            max_steps = 10
            for _ in range(max_steps):
                await self._fill_current_page()

                if await self._is_final_submit():
                    logger.info("Reached final submit - stopping for human review")
                    return ApplicationStatus.REVIEW

                if not await self._advance_to_next():
                    break

                await self.page.wait_for_timeout(1500)

            return ApplicationStatus.REVIEW

        except PlaywrightTimeout as e:
            logger.error(f"Timeout during Indeed application: {e}")
            return ApplicationStatus.FAILED
        except Exception as e:
            logger.error(f"Failed to fill Indeed application: {e}")
            return ApplicationStatus.FAILED

    async def click_submit(self) -> bool:
        try:
            submit_btn = await self.page.wait_for_selector(
                self.SUBMIT_BUTTON, timeout=5000
            )
            if submit_btn:
                await submit_btn.click()
                await self.page.wait_for_timeout(2000)
                logger.info("Indeed application submitted successfully")
                return True
        except PlaywrightTimeout:
            logger.error("Indeed submit button not found")
        except Exception as e:
            logger.error(f"Failed to click Indeed submit: {e}")
        return False

    async def _click_apply(self) -> None:
        logger.debug("Clicking Apply button")
        btn = await self.page.wait_for_selector(self.APPLY_BUTTON, timeout=10000)
        await btn.click()
        await self.page.wait_for_timeout(1500)

    async def _fill_current_page(self) -> None:
        await self._fill_contact_info()
        await self._fill_resume()
        await self._fill_questions()

    async def _fill_contact_info(self) -> None:
        field_mappings = [
            ('input[name*="name"], input[id*="name"]', self.defaults.full_name),
            ('input[name*="email"], input[id*="email"], input[type="email"]', self.defaults.email),
            ('input[name*="phone"], input[id*="phone"], input[type="tel"]', self.defaults.phone),
            ('input[name*="location"], input[id*="location"], input[id*="city"]', self.defaults.location),
        ]

        for selector, value in field_mappings:
            await self._fill_field_if_empty(selector, value)

    async def _fill_field_if_empty(self, selector: str, value: str) -> None:
        try:
            fields = await self.page.query_selector_all(selector)
            for field in fields:
                if not await field.is_visible():
                    continue
                current_value = await field.input_value()
                if not current_value.strip():
                    await field.fill(value)
                    logger.debug(f"Filled field: {selector}")
                    break
        except Exception:
            pass

    async def _fill_resume(self) -> None:
        try:
            upload_input = await self.page.query_selector(
                'input[type="file"][accept*="pdf"], input[type="file"]'
            )
            if upload_input:
                await upload_input.set_input_files(self.defaults.resume_path)
                logger.debug("Uploaded resume to Indeed")
        except Exception as e:
            logger.debug(f"Indeed resume upload skipped: {e}")

    async def _fill_questions(self) -> None:
        await self._handle_text_questions()
        await self._handle_select_questions()
        await self._handle_radio_questions()
        await self._handle_checkbox_questions()

    async def _handle_text_questions(self) -> None:
        try:
            inputs = await self.page.query_selector_all(
                'input[type="text"], input[type="number"], textarea'
            )

            for input_el in inputs:
                if not await input_el.is_visible():
                    continue

                input_id = await input_el.get_attribute("id") or ""
                input_name = await input_el.get_attribute("name") or ""
                identifier = f"{input_id} {input_name}".lower()

                current = await input_el.input_value()
                if current.strip():
                    continue

                value = self._get_value_for_field(identifier)
                if value:
                    await input_el.fill(value)
                    logger.debug(f"Filled question field: {identifier}")

        except Exception:
            pass

    def _get_value_for_field(self, identifier: str) -> str | None:
        mappings = {
            ("years", "experience"): str(self.defaults.years_experience),
            ("salary",): str(self.defaults.salary_expectation_min),
            ("compensation",): str(self.defaults.salary_expectation_min),
            ("linkedin",): self.defaults.linkedin_url,
            ("github",): self.defaults.github_url,
            ("website", "portfolio"): self.defaults.website_url,
            ("notice", "start"): self.defaults.notice_period,
        }

        for keywords, value in mappings.items():
            if any(kw in identifier for kw in keywords):
                return value
        return None

    async def _handle_select_questions(self) -> None:
        try:
            selects = await self.page.query_selector_all("select")

            for select in selects:
                if not await select.is_visible():
                    continue

                select_id = await select.get_attribute("id") or ""
                select_name = await select.get_attribute("name") or ""
                identifier = f"{select_id} {select_name}".lower()

                await self._select_appropriate_option(select, identifier)

        except Exception:
            pass

    async def _select_appropriate_option(self, select, identifier: str) -> None:
        try:
            options = await select.query_selector_all("option")
            if len(options) <= 1:
                return

            if "years" in identifier or "experience" in identifier:
                await self._select_years_option(select, options)
            elif "authorization" in identifier or "authorized" in identifier:
                await self._select_yes_option(select, options)
            elif "sponsorship" in identifier:
                answer = "yes" if self.defaults.sponsorship_required else "no"
                await self._select_matching_option(select, options, answer)
            elif "relocate" in identifier:
                answer = "yes" if self.defaults.willing_to_relocate else "no"
                await self._select_matching_option(select, options, answer)

        except Exception:
            pass

    async def _select_years_option(self, select, options) -> None:
        years = self.defaults.years_experience

        for option in options:
            text = (await option.inner_text()).lower()
            value = await option.get_attribute("value") or ""

            if str(years) in text or str(years) == value:
                await select.select_option(value=value)
                return

        if options:
            last_value = await options[-1].get_attribute("value")
            if last_value:
                await select.select_option(value=last_value)

    async def _select_yes_option(self, select, options) -> None:
        await self._select_matching_option(select, options, "yes")

    async def _select_matching_option(self, select, options, target: str) -> None:
        for option in options:
            text = (await option.inner_text()).lower()
            value = await option.get_attribute("value") or ""

            if target in text or target in value.lower():
                await select.select_option(value=value)
                return

    async def _handle_radio_questions(self) -> None:
        try:
            fieldsets = await self.page.query_selector_all("fieldset")

            for fieldset in fieldsets:
                if not await fieldset.is_visible():
                    continue

                legend = await fieldset.query_selector("legend")
                label = await fieldset.query_selector("label")
                question_text = ""

                if legend:
                    question_text = (await legend.inner_text()).lower()
                elif label:
                    question_text = (await label.inner_text()).lower()

                if not question_text:
                    continue

                answer = self._determine_radio_answer(question_text)
                if answer:
                    await self._click_radio_answer(fieldset, answer)

        except Exception:
            pass

    def _determine_radio_answer(self, question: str) -> str | None:
        yes_patterns = [
            "authorized",
            "legally authorized",
            "eligible to work",
            "18 years",
            "background check",
        ]

        conditional_patterns = {
            "sponsorship": "yes" if self.defaults.sponsorship_required else "no",
            "relocate": "yes" if self.defaults.willing_to_relocate else "no",
            "remote": "yes",
        }

        for pattern in yes_patterns:
            if pattern in question:
                return "yes"

        for pattern, answer in conditional_patterns.items():
            if pattern in question:
                return answer

        return None

    async def _click_radio_answer(self, fieldset, answer: str) -> None:
        try:
            radios = await fieldset.query_selector_all('input[type="radio"]')

            for radio in radios:
                label = await self.page.evaluate(
                    """(radio) => {
                        const label = document.querySelector(`label[for="${radio.id}"]`);
                        return label ? label.innerText : '';
                    }""",
                    radio,
                )

                if answer in label.lower():
                    await radio.click()
                    return

            value_radio = await fieldset.query_selector(
                f'input[type="radio"][value*="{answer}" i]'
            )
            if value_radio:
                await value_radio.click()

        except Exception:
            pass

    async def _handle_checkbox_questions(self) -> None:
        try:
            checkboxes = await self.page.query_selector_all('input[type="checkbox"]')

            for checkbox in checkboxes:
                if not await checkbox.is_visible():
                    continue

                if await checkbox.is_checked():
                    continue

                label_text = await self.page.evaluate(
                    """(cb) => {
                        const label = document.querySelector(`label[for="${cb.id}"]`);
                        return label ? label.innerText : '';
                    }""",
                    checkbox,
                )

                lower_label = label_text.lower()

                required_checks = [
                    "acknowledge",
                    "agree",
                    "certify",
                    "confirm",
                    "consent",
                ]

                if any(kw in lower_label for kw in required_checks):
                    await checkbox.click()
                    logger.debug(f"Checked required checkbox: {label_text[:50]}")

        except Exception:
            pass

    async def _is_final_submit(self) -> bool:
        try:
            page_text = await self.page.inner_text("body")
            lower_text = page_text.lower()

            final_indicators = [
                "review your application",
                "submit your application",
                "ready to submit",
                "review and submit",
            ]

            return any(indicator in lower_text for indicator in final_indicators)
        except Exception:
            return False

    async def _advance_to_next(self) -> bool:
        try:
            continue_btn = await self.page.query_selector(self.CONTINUE_BUTTON)
            if continue_btn and await continue_btn.is_visible():
                btn_text = (await continue_btn.inner_text()).lower()

                if "submit" in btn_text:
                    return False

                await continue_btn.click()
                return True

            return False
        except Exception:
            return False
