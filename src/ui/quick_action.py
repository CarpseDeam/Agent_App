import asyncio
import webbrowser
from datetime import datetime
from typing import Callable, TYPE_CHECKING

from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QLabel,
    QSlider,
    QCheckBox,
    QTextEdit,
    QDialog,
    QDialogButtonBox,
    QMessageBox,
    QSplitter,
    QProgressDialog,
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QColor
from loguru import logger

from src.contracts import JobPosting, MatchResult
from src.storage import JobDatabase
from src.generation import CoverLetterGenerator

if TYPE_CHECKING:
    from src.apply.base import JobApplicator


def relative_time(posted_date: datetime | None) -> str:
    if not posted_date:
        return "Unknown"
    delta = datetime.now() - posted_date
    hours = delta.total_seconds() / 3600
    if hours < 1:
        return f"{int(delta.total_seconds() / 60)} min ago"
    elif hours < 24:
        return f"{int(hours)} hours ago"
    elif hours < 48:
        return "Yesterday"
    elif hours < 168:
        return f"{int(hours / 24)} days ago"
    else:
        return posted_date.strftime("%m/%d")


def freshness_badge(posted_date: datetime | None) -> str:
    if not posted_date:
        return ""
    hours = (datetime.now() - posted_date).total_seconds() / 3600
    if hours < 24:
        return "[NEW]"
    elif hours < 48:
        return "[FRESH]"
    return ""


class JobDetailDialog(QDialog):
    def __init__(
        self,
        job: JobPosting,
        match: MatchResult,
        generator: CoverLetterGenerator,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._job = job
        self._match = match
        self._generator = generator
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setWindowTitle(f"{self._job.title} at {self._job.company}")
        self.setMinimumSize(800, 600)

        layout = QVBoxLayout(self)

        header = QLabel(f"<h2>{self._job.title}</h2><h3>{self._job.company}</h3>")
        layout.addWidget(header)

        info_layout = QHBoxLayout()
        info_layout.addWidget(QLabel(f"Location: {self._job.location or 'Not specified'}"))
        info_layout.addWidget(QLabel(f"Remote: {self._job.remote_type}"))
        info_layout.addWidget(QLabel(f"Score: {self._match.score:.0%}"))
        if self._job.salary_min and self._job.salary_max:
            salary = f"${self._job.salary_min:,} - ${self._job.salary_max:,}"
            info_layout.addWidget(QLabel(f"Salary: {salary}"))
        info_layout.addStretch()
        layout.addLayout(info_layout)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)

        left_layout.addWidget(QLabel("<b>Reasoning:</b>"))
        reasoning = QTextEdit()
        reasoning.setPlainText(self._match.reasoning)
        reasoning.setReadOnly(True)
        reasoning.setMaximumHeight(100)
        left_layout.addWidget(reasoning)

        if self._match.capability_matches:
            left_layout.addWidget(QLabel("<b>Capability Matches:</b>"))
            caps = QTextEdit()
            caps.setPlainText("\n".join(f"- {c}" for c in self._match.capability_matches))
            caps.setReadOnly(True)
            caps.setMaximumHeight(80)
            left_layout.addWidget(caps)

        if self._match.gaps:
            left_layout.addWidget(QLabel("<b>Gaps:</b>"))
            gaps = QTextEdit()
            gaps.setPlainText("\n".join(f"- {g}" for g in self._match.gaps))
            gaps.setReadOnly(True)
            gaps.setMaximumHeight(80)
            left_layout.addWidget(gaps)

        if self._match.bridge_suggestions:
            left_layout.addWidget(QLabel("<b>Bridge Suggestions:</b>"))
            bridges = QTextEdit()
            bridges.setPlainText("\n".join(f"- {b}" for b in self._match.bridge_suggestions))
            bridges.setReadOnly(True)
            bridges.setMaximumHeight(80)
            left_layout.addWidget(bridges)

        splitter.addWidget(left_widget)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.addWidget(QLabel("<b>Job Description:</b>"))
        desc = QTextEdit()
        desc.setPlainText(self._job.description)
        desc.setReadOnly(True)
        right_layout.addWidget(desc)

        splitter.addWidget(right_widget)
        splitter.setSizes([400, 400])

        layout.addWidget(splitter, 1)

        button_layout = QHBoxLayout()

        self._cover_letter_btn = QPushButton("Generate Cover Letter")
        self._cover_letter_btn.clicked.connect(self._generate_cover_letter)
        button_layout.addWidget(self._cover_letter_btn)

        open_url_btn = QPushButton("Open in Browser")
        open_url_btn.clicked.connect(self._open_url)
        button_layout.addWidget(open_url_btn)

        button_layout.addStretch()

        button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        button_box.rejected.connect(self.reject)
        button_layout.addWidget(button_box)

        layout.addLayout(button_layout)

    def _generate_cover_letter(self) -> None:
        self._cover_letter_btn.setEnabled(False)
        self._cover_letter_btn.setText("Generating...")

        QTimer.singleShot(100, self._do_generate)

    def _do_generate(self) -> None:
        try:
            loop = asyncio.new_event_loop()
            cover_letter = loop.run_until_complete(
                self._generator.generate(self._job, self._match)
            )
            loop.close()

            dialog = QDialog(self)
            dialog.setWindowTitle("Generated Cover Letter")
            dialog.setMinimumSize(600, 400)

            layout = QVBoxLayout(dialog)

            text_edit = QTextEdit()
            text_edit.setPlainText(cover_letter)
            layout.addWidget(text_edit)

            copy_btn = QPushButton("Copy to Clipboard")
            copy_btn.clicked.connect(lambda: self._copy_to_clipboard(cover_letter))
            layout.addWidget(copy_btn)

            dialog.exec()
        except Exception as e:
            logger.error(f"Failed to generate cover letter: {e}")
            QMessageBox.warning(self, "Error", f"Failed to generate cover letter: {e}")
        finally:
            self._cover_letter_btn.setEnabled(True)
            self._cover_letter_btn.setText("Generate Cover Letter")

    def _copy_to_clipboard(self, text: str) -> None:
        from PyQt6.QtWidgets import QApplication
        clipboard = QApplication.clipboard()
        clipboard.setText(text)

    def _open_url(self) -> None:
        webbrowser.open(self._job.url)


class QuickActionWindow(QWidget):
    def __init__(
        self,
        database: JobDatabase,
        cover_letter_generator: CoverLetterGenerator,
        run_async: Callable[[asyncio.coroutine], None],
        applicators: list["JobApplicator"] | None = None,
    ):
        super().__init__()
        self._database = database
        self._generator = cover_letter_generator
        self._run_async = run_async
        self._applicators = applicators or []
        self._matches: list[tuple[JobPosting, MatchResult]] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setWindowTitle("Job Matches")
        self.setMinimumSize(700, 500)

        layout = QVBoxLayout(self)

        header_layout = QHBoxLayout()
        header = QLabel("<h2>Top Job Matches</h2>")
        header_layout.addWidget(header)
        header_layout.addStretch()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh)
        header_layout.addWidget(refresh_btn)
        layout.addLayout(header_layout)

        filter_layout = QHBoxLayout()

        self._unreviewed_check = QCheckBox("Show only unreviewed")
        self._unreviewed_check.stateChanged.connect(self.refresh)
        filter_layout.addWidget(self._unreviewed_check)

        filter_layout.addWidget(QLabel("Min score:"))
        self._score_slider = QSlider(Qt.Orientation.Horizontal)
        self._score_slider.setMinimum(0)
        self._score_slider.setMaximum(100)
        self._score_slider.setValue(0)
        self._score_slider.setMaximumWidth(150)
        self._score_slider.valueChanged.connect(self._on_slider_changed)
        filter_layout.addWidget(self._score_slider)

        self._score_label = QLabel("0%")
        self._score_label.setMinimumWidth(40)
        filter_layout.addWidget(self._score_label)

        filter_layout.addStretch()
        layout.addLayout(filter_layout)

        self._list_widget = QListWidget()
        self._list_widget.setFont(QFont("Consolas", 10))
        self._list_widget.itemDoubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self._list_widget, 1)

        button_layout = QHBoxLayout()

        view_btn = QPushButton("View Details")
        view_btn.clicked.connect(self._view_details)
        button_layout.addWidget(view_btn)

        cover_btn = QPushButton("Generate Cover Letter")
        cover_btn.clicked.connect(self._generate_cover_letter)
        button_layout.addWidget(cover_btn)

        open_btn = QPushButton("Open URL")
        open_btn.clicked.connect(self._open_url)
        button_layout.addWidget(open_btn)

        self._apply_btn = QPushButton("Apply")
        self._apply_btn.clicked.connect(self._start_apply)
        button_layout.addWidget(self._apply_btn)

        button_layout.addStretch()

        dismiss_btn = QPushButton("Dismiss")
        dismiss_btn.clicked.connect(self._dismiss)
        button_layout.addWidget(dismiss_btn)

        layout.addLayout(button_layout)

    def _on_slider_changed(self, value: int) -> None:
        self._score_label.setText(f"{value}%")
        self.refresh()

    def refresh(self) -> None:
        self._run_async(self._load_matches())

    async def _load_matches(self) -> None:
        try:
            min_score = self._score_slider.value() / 100.0

            if self._unreviewed_check.isChecked():
                self._matches = await self._database.get_unreviewed_matches(min_score)
            else:
                self._matches = await self._database.get_prioritized_matches(limit=50)
                self._matches = [(j, m) for j, m in self._matches if m.priority_score >= min_score]

            self._matches = self._matches[:10]
            self._update_list()
            logger.debug(f"Loaded {len(self._matches)} matches")
        except Exception as e:
            logger.error(f"Failed to load matches: {e}")

    def _update_list(self) -> None:
        self._list_widget.clear()

        sorted_matches = sorted(self._matches, key=lambda x: x[1].priority_score, reverse=True)

        for job, match in sorted_matches:
            reviewed = "[R]" if match.reviewed else "[ ]"
            score_pct = f"{match.score:.0%}"
            priority_pct = f"{match.priority_score:.0%}"
            badge = freshness_badge(job.posted_date)
            posted = relative_time(job.posted_date)

            badge_part = f"{badge} " if badge else ""
            text = f"{reviewed} {priority_pct:>4} | {badge_part}{job.title[:30]:<30} | {job.company[:20]:<20} | {posted}"

            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, job.id)

            if badge == "[NEW]":
                item.setBackground(QColor(230, 255, 230))
            elif badge == "[FRESH]":
                item.setBackground(QColor(240, 250, 255))

            if match.priority_score >= 0.8:
                item.setForeground(Qt.GlobalColor.darkGreen)
            elif match.priority_score >= 0.6:
                item.setForeground(Qt.GlobalColor.darkBlue)
            elif match.priority_score < 0.4:
                item.setForeground(Qt.GlobalColor.gray)

            self._list_widget.addItem(item)

    def _get_selected_match(self) -> tuple[JobPosting, MatchResult] | None:
        current = self._list_widget.currentItem()
        if not current:
            return None

        job_id = current.data(Qt.ItemDataRole.UserRole)
        for job, match in self._matches:
            if job.id == job_id:
                return job, match
        return None

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        self._view_details()

    def _view_details(self) -> None:
        selected = self._get_selected_match()
        if not selected:
            return

        job, match = selected
        self._run_async(self._database.mark_reviewed(job.id))

        dialog = JobDetailDialog(job, match, self._generator, self)
        dialog.exec()

        self.refresh()

    def _generate_cover_letter(self) -> None:
        selected = self._get_selected_match()
        if not selected:
            return

        job, match = selected
        dialog = JobDetailDialog(job, match, self._generator, self)
        dialog._generate_cover_letter()

    def _open_url(self) -> None:
        selected = self._get_selected_match()
        if not selected:
            return

        job, _ = selected
        webbrowser.open(job.url)

    def _dismiss(self) -> None:
        selected = self._get_selected_match()
        if not selected:
            return

        job, _ = selected
        self._run_async(self._database.mark_dismissed(job.id))
        self.refresh()

    def set_applicators(self, applicators: list["JobApplicator"]) -> None:
        self._applicators = applicators

    def _start_apply(self) -> None:
        selected = self._get_selected_match()
        if not selected:
            return

        job, match = selected

        applicator = None
        for app in self._applicators:
            loop = asyncio.new_event_loop()
            try:
                can_apply = loop.run_until_complete(app.can_apply(job.url))
                if can_apply:
                    applicator = app
                    break
            finally:
                loop.close()

        if not applicator:
            webbrowser.open(job.url)
            QMessageBox.information(
                self,
                "Manual Application",
                "No automated applicator available for this job.\nOpened in browser for manual application.",
            )
            return

        self._apply_btn.setEnabled(False)
        self._apply_btn.setText("Filling...")
        self._run_async(self._database.update_application_status(job.id, "filling"))

        QTimer.singleShot(100, lambda: self._do_apply(job, match, applicator))

    def _do_apply(self, job: JobPosting, match: MatchResult, applicator: "JobApplicator") -> None:
        try:
            loop = asyncio.new_event_loop()
            status = loop.run_until_complete(applicator.fill_application(job, match))
            loop.close()

            self._run_async(self._database.update_application_status(job.id, status.value))

            if status.value == "review":
                QMessageBox.information(
                    self,
                    "Ready for Review",
                    "Application form is filled.\nPlease review and click Submit in the browser.",
                )
            elif status.value == "submitted":
                self._run_async(self._database.mark_applied(job.id))
                QMessageBox.information(self, "Applied", "Application submitted successfully!")
            elif status.value == "failed":
                QMessageBox.warning(self, "Failed", "Application failed. Please apply manually.")

        except Exception as e:
            logger.error(f"Application failed: {e}")
            self._run_async(self._database.update_application_status(job.id, "failed", str(e)))
            QMessageBox.warning(self, "Error", f"Application error: {e}")
        finally:
            self._apply_btn.setEnabled(True)
            self._apply_btn.setText("Apply")
            self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
