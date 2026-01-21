from typing import Callable

from PyQt6.QtWidgets import QSystemTrayIcon, QMenu, QApplication
from PyQt6.QtGui import QIcon, QAction, QPixmap, QPainter, QColor, QBrush
from PyQt6.QtCore import Qt, QSize
from loguru import logger


class JobAgentTray:
    def __init__(
        self,
        on_show_matches: Callable[[], None],
        on_pause_resume: Callable[[], None],
        on_quit: Callable[[], None],
    ):
        self._on_show_matches = on_show_matches
        self._on_pause_resume = on_pause_resume
        self._on_quit = on_quit
        self._is_paused = False
        self._app = QApplication.instance()

        self._tray = QSystemTrayIcon()
        self._tray.setIcon(self._create_icon(QColor(0, 150, 0)))
        self._tray.setToolTip("Job Hunting Agent - Running")

        self._menu = self._create_menu()
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

    def _create_icon(self, color: QColor) -> QIcon:
        size = 64
        pixmap = QPixmap(QSize(size, size))
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(4, 4, size - 8, size - 8)
        painter.end()

        return QIcon(pixmap)

    def _create_menu(self) -> QMenu:
        menu = QMenu()

        self._show_action = QAction("Show Matches", menu)
        self._show_action.triggered.connect(self._on_show_matches)
        menu.addAction(self._show_action)

        menu.addSeparator()

        self._pause_action = QAction("Pause", menu)
        self._pause_action.triggered.connect(self._handle_pause_resume)
        menu.addAction(self._pause_action)

        menu.addSeparator()

        self._settings_action = QAction("Settings", menu)
        self._settings_action.setEnabled(False)
        menu.addAction(self._settings_action)

        menu.addSeparator()

        self._quit_action = QAction("Quit", menu)
        self._quit_action.triggered.connect(self._on_quit)
        menu.addAction(self._quit_action)

        return menu

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._on_show_matches()

    def _handle_pause_resume(self) -> None:
        self._on_pause_resume()

    def show(self) -> None:
        self._tray.show()
        logger.info("System tray icon shown")

    def hide(self) -> None:
        self._tray.hide()

    def set_paused(self, paused: bool) -> None:
        self._is_paused = paused
        if paused:
            self._tray.setIcon(self._create_icon(QColor(255, 165, 0)))
            self._tray.setToolTip("Job Hunting Agent - Paused")
            self._pause_action.setText("Resume")
        else:
            self._tray.setIcon(self._create_icon(QColor(0, 150, 0)))
            self._tray.setToolTip("Job Hunting Agent - Running")
            self._pause_action.setText("Pause")

    def show_notification(self, title: str, message: str, score: float) -> None:
        if not self._tray.supportsMessages():
            logger.warning("System tray notifications not supported")
            return

        if score >= 0.9:
            icon = QSystemTrayIcon.MessageIcon.Information
        elif score >= 0.75:
            icon = QSystemTrayIcon.MessageIcon.Information
        else:
            icon = QSystemTrayIcon.MessageIcon.NoIcon

        self._tray.showMessage(title, message, icon, 5000)
        logger.info(f"Notification shown: {title} - {message}")

    def is_paused(self) -> bool:
        return self._is_paused
