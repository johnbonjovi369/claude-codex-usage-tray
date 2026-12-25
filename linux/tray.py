#!/usr/bin/env python3
"""KDE system tray display for Codex and Claude subscription limits."""

from __future__ import annotations

import datetime as dt
import sys

from PyQt6.QtCore import QEvent, QObject, QProcess, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu,
                             QProgressBar, QPushButton, QSystemTrayIcon, QVBoxLayout)

from usage import Usage, Window, claude_cli, refresh


def percent(window: Window) -> str:
    return "–" if window.used is None else f"{window.used:.0f} %"


def reset_label(value: str | int | None) -> str:
    if value is None:
        return ""
    try:
        if isinstance(value, (int, float)):
            stamp = dt.datetime.fromtimestamp(value, dt.timezone.utc)
        else:
            stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return " · Reset " + stamp.astimezone().strftime("%d.%m. %H:%M")
    except (TypeError, ValueError, OverflowError):
        return ""


def text_bar(window: Window, width: int = 10) -> str:
    if window.used is None:
        return "–" * width
    filled = round(window.used / 100 * width)
    return "█" * filled + "░" * (width - filled)


def make_icon(codex: Usage | None, claude: Usage | None, dark: bool) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    track = QColor("#58626e" if dark else "#cbd2d8")
    for y, usage, color in (
        (8, codex, QColor("#19a999" if dark else "#007f75")),
        (40, claude, QColor("#d78154" if dark else "#b05225")),
    ):
        area = QRectF(3, y, 58, 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(area, 7, 7)
        used = usage.short.used if usage else None
        if used is not None and used > 0:
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(3, y, max(3, 58 * used / 100), 16), 7, 7)
    painter.end()
    return QIcon(pixmap)


class UsagePopup(QFrame):
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("UsagePopup")
        self.setMinimumWidth(340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(7)
        self.rows = {}
        self.resets = {}
        self.errors = {}
        for provider, title in (("gpt", "GPT / Codex"), ("claude", "Claude")):
            heading = QLabel(title)
            font = heading.font()
            font.setBold(True)
            heading.setFont(font)
            layout.addWidget(heading)
            error = QLabel()
            error.setWordWrap(True)
            error.setVisible(False)
            layout.addWidget(error)
            self.errors[provider] = error
            for key, label in (("short", "5 h"), ("week", "7 Tage")):
                row = QHBoxLayout()
                row.setSpacing(8)
                label_widget = QLabel(label)
                label_widget.setFixedWidth(43)
                row.addWidget(label_widget)
                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setTextVisible(False)
                bar.setFixedHeight(11)
                row.addWidget(bar, 1)
                number = QLabel("–")
                number.setMinimumWidth(number.fontMetrics().horizontalAdvance("100 %"))
                number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                row.addWidget(number)
                layout.addLayout(row)
                self.rows[(provider, key)] = (bar, number)
                reset = QLabel()
                reset.setAlignment(Qt.AlignmentFlag.AlignRight)
                layout.addWidget(reset)
                self.resets[(provider, key)] = reset
            if provider == "gpt":
                layout.addSpacing(5)
        self.login = QPushButton("Bei Claude anmelden …")
        layout.addWidget(self.login)
        footer = QHBoxLayout()
        self.status = QLabel("Wird geladen …")
        footer.addWidget(self.status)
        self.reload = QPushButton("Aktualisieren")
        footer.addWidget(self.reload)
        layout.addLayout(footer)

    def set_theme(self, dark: bool) -> None:
        background = "#252932" if dark else "#f6f8fa"
        foreground = "#ffffff" if dark else "#17212b"
        border = "#515b66" if dark else "#cbd2d8"
        track = "#58626e" if dark else "#d5dbe0"
        self.setStyleSheet(
            f"QFrame#UsagePopup {{ background: {background}; border: 1px solid {border}; border-radius: 9px; }}"
            f"QLabel {{ color: {foreground}; border: none; }}"
        )
        for (provider, _), (bar, _) in self.rows.items():
            color = ("#19a999" if dark else "#007f75") if provider == "gpt" else ("#d78154" if dark else "#b05225")
            bar.setStyleSheet(
                f"QProgressBar {{ background: {track}; border: none; border-radius: 5px; }}"
                f"QProgressBar::chunk {{ background: {color}; border-radius: 5px; }}"
            )

    def set_values(self, values: tuple[Usage, Usage]) -> None:
        for provider, usage in zip(("gpt", "claude"), values):
            self.errors[provider].setText(usage.error)
            self.errors[provider].setVisible(bool(usage.error))
            for key in ("short", "week"):
                window = getattr(usage, key)
                bar, number = self.rows[(provider, key)]
                bar.setValue(round(window.used or 0))
                number.setText(percent(window))
                reset = self.resets[(provider, key)]
                reset.setText(reset_label(window.resets_at).lstrip(" ·"))
                reset.setVisible(bool(reset.text()))
        self.adjustSize()


class Worker(QObject):
    done = pyqtSignal(object)

    def run(self) -> None:
        self.done.emit(refresh())


class Tray(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.app.setQuitOnLastWindowClosed(False)
        self.values: tuple[Usage, Usage] | None = None
        self.icon = QSystemTrayIcon(make_icon(None, None, self.dark_mode()), self.app)
        self.menu = QMenu()
        self.icon.setContextMenu(self.menu)
        self.icon.setToolTip("AI-Abolimits werden geladen …")
        self.icon.activated.connect(self.toggle_popup)
        self.icon.show()
        self.popup = UsagePopup()
        self.login_process = QProcess(self)
        self.login_process.finished.connect(self.login_finished)
        self.login_process.errorOccurred.connect(self.login_error)
        self.login_action = self.menu.addAction("Bei Claude anmelden …", self.login)
        self.popup.login.clicked.connect(self.login)
        self.popup.reload.clicked.connect(self.update)
        self.refresh_pending = False
        self.popup.set_theme(self.dark_mode())
        self.app.installEventFilter(self)
        self.app.styleHints().colorSchemeChanged.connect(self.redraw_icon)
        self.thread: QThread | None = None
        self.worker: Worker | None = None
        self.app.aboutToQuit.connect(self.shutdown)
        self.timer = QTimer(self)
        self.timer.setInterval(5 * 60 * 1000)
        self.timer.timeout.connect(self.update)
        self.timer.start()
        QTimer.singleShot(0, self.update)

    def dark_mode(self) -> bool:
        scheme = self.app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
        return self.app.palette().window().color().lightness() < 128

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.app and event.type() == QEvent.Type.ApplicationPaletteChange:
            QTimer.singleShot(0, self.redraw_icon)
        return False

    def redraw_icon(self) -> None:
        codex, claude = self.values if self.values else (None, None)
        self.icon.setIcon(make_icon(codex, claude, self.dark_mode()))
        self.popup.set_theme(self.dark_mode())

    def toggle_popup(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason != QSystemTrayIcon.ActivationReason.Trigger:
            return
        if self.popup.isVisible():
            self.popup.hide()
            return
        self.popup.adjustSize()
        position = QCursor.pos()
        screen = self.app.screenAt(position) or self.app.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            x = max(available.left() + 4,
                    min(position.x() - self.popup.width() // 2,
                        available.right() - self.popup.width() - 4))
            y = position.y() - self.popup.height() - 16
            if y < available.top() + 4:
                y = position.y() + 16
            self.popup.move(x, y)
        self.popup.show()
        self.popup.raise_()

    def login(self) -> None:
        executable = claude_cli()
        if not executable:
            self.icon.showMessage("Claude", "Claude Code wurde nicht gefunden.")
            return
        self.popup.hide()
        self.login_action.setEnabled(False)
        self.popup.login.setEnabled(False)
        self.login_process.start("konsole", ["--separate", "-e", executable,
                                             "auth", "login", "--claudeai"])

    def login_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self.icon.showMessage("Claude", "KDE Konsole konnte nicht starten.")
            self.login_finished()

    def login_finished(self) -> None:
        self.login_action.setEnabled(True)
        self.popup.login.setEnabled(True)
        if self.thread is None:
            self.update()
        else:
            self.refresh_pending = True

    def update(self) -> None:
        if self.thread is not None:
            return
        self.popup.status.setText("Wird aktualisiert …")
        self.popup.reload.setEnabled(False)
        self.thread = QThread(self)
        self.worker = Worker()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.done.connect(self.show_results)
        self.worker.done.connect(self.thread.quit)
        self.worker.done.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self.clear_thread)
        self.thread.start()

    def clear_thread(self) -> None:
        self.thread = None
        self.worker = None
        self.popup.reload.setEnabled(True)
        if self.refresh_pending:
            self.refresh_pending = False
            self.update()

    def shutdown(self) -> None:
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait(25000)

    def show_results(self, values: tuple[Usage, Usage]) -> None:
        self.values = values
        self.redraw_icon()
        self.popup.set_values(values)
        self.popup.status.setText(dt.datetime.now().strftime("Abfrage um %H:%M"))
        tooltip = []
        self.menu.removeAction(self.login_action)
        self.menu.clear()
        for usage in values:
            tooltip.append(
                f"{usage.name}\n  5 h  {text_bar(usage.short)}  {percent(usage.short)}"
                f"\n  7 d  {text_bar(usage.week)}  {percent(usage.week)}")
            heading = self.menu.addAction(usage.name)
            heading.setEnabled(False)
            self.menu.addAction(
                "5 h  " + text_bar(usage.short) + "  " + percent(usage.short)
                + reset_label(usage.short.resets_at)).setEnabled(False)
            self.menu.addAction(
                "7 d  " + text_bar(usage.week) + "  " + percent(usage.week)
                + reset_label(usage.week.resets_at)).setEnabled(False)
            if usage.error:
                tooltip[-1] = f"{usage.name}\n{usage.error}"
                self.menu.addAction(usage.error).setEnabled(False)
            if usage.name == "Claude":
                self.menu.addAction(self.login_action)
            self.menu.addSeparator()
        self.icon.setToolTip("\n\n".join(tooltip))
        self.menu.addAction("Jetzt aktualisieren", self.update)
        self.menu.addAction("Beenden", self.app.quit)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("AI Abo-Limits")
    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("Kein System-Tray verfügbar", file=sys.stderr)
        return 1
    tray = Tray(app)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
