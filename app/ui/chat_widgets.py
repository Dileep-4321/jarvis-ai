"""JARVIS AI Chat, Welcome, Voice Dock, Toast, and Security Confirmation Widgets"""
import html
import re
from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QTextDocument, QKeyEvent
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QFrame,
    QLabel,
    QPushButton,
    QPlainTextEdit,
    QTextBrowser,
    QSizePolicy,
    QApplication,
    QDialog,
)

from app.ui.reactor import ReactorWidget, ReactorState
from app.ui.waveform import WaveformWidget


_CODE_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```")


def _inline_markdown_to_html(text: str) -> str:
    """Convert basic inline and block markdown (outside fenced code blocks) to clean Qt HTML."""
    lines = text.splitlines()
    html_lines: list[str] = []
    in_list = False

    def fmt_inline(s: str) -> str:
        s = html.escape(s)
        # Inline code
        s = re.sub(
            r"`([^`]+)`",
            r'<code style="background-color:#15223B;color:#38BDF8;padding:1px 5px;border-radius:4px;font-family:\'SF Mono\',Menlo,monospace;">\1</code>',
            s,
        )
        # Bold
        s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
        # Italic
        s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", s)
        # Links
        s = re.sub(
            r"\[([^\]]+)\]\((https?://[^)]+)\)",
            r'<a href="\2" style="color:#38BDF8;text-decoration:none;">\1</a>',
            s,
        )
        return s

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("### "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f'<div style="font-size:14px;font-weight:700;color:#F8FAFC;margin:8px 0 4px 0;">{fmt_inline(stripped[4:])}</div>')
        elif stripped.startswith("## "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f'<div style="font-size:15px;font-weight:700;color:#F8FAFC;margin:10px 0 4px 0;">{fmt_inline(stripped[3:])}</div>')
        elif stripped.startswith("# "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f'<div style="font-size:16px;font-weight:700;color:#F8FAFC;margin:10px 0 6px 0;">{fmt_inline(stripped[2:])}</div>')
        elif stripped.startswith("- ") or stripped.startswith("* "):
            if not in_list:
                html_lines.append('<ul style="margin:4px 0 6px 18px;padding:0;">')
                in_list = True
            html_lines.append(f'<li style="margin:2px 0;">{fmt_inline(stripped[2:])}</li>')
        elif stripped == "":
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append('<div style="height:6px;"></div>')
        else:
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f'<div style="margin:2px 0;line-height:1.55;">{fmt_inline(line)}</div>')

    if in_list:
        html_lines.append("</ul>")

    return "".join(html_lines)


def _auto_fit_browser(browser: QTextBrowser) -> None:
    """Resize a QTextBrowser cleanly to fit its rendered document height without clipping."""
    doc: QTextDocument = browser.document()
    width = max(260, browser.viewport().width() - 4)
    doc.setTextWidth(width)
    layout_size = doc.documentLayout().documentSize()
    height = int(layout_size.height()) + 16
    browser.setMinimumHeight(max(26, height))
    browser.setMaximumHeight(max(26, height))


class CodeBlockWidget(QFrame):
    """Styled code block card with language tag and one-click Copy button."""

    def __init__(self, code: str, language: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("codeBlockFrame")
        self._code = code

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 0)
        lang_lbl = QLabel((language or "code").upper())
        lang_lbl.setObjectName("codeHeaderLabel")
        header.addWidget(lang_lbl)
        header.addStretch()

        self.copy_btn = QPushButton("Copy Code")
        self.copy_btn.setObjectName("tinyActionBtn")
        self.copy_btn.setCursor(Qt.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy_code)
        header.addWidget(self.copy_btn)
        layout.addLayout(header)

        self.editor = QPlainTextEdit()
        self.editor.setObjectName("codeContent")
        self.editor.setReadOnly(True)
        self.editor.setPlainText(code.rstrip("\n"))
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.editor.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.editor.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        line_count = max(1, code.rstrip("\n").count("\n") + 1)
        height = min(320, max(44, line_count * 19 + 18))
        self.editor.setFixedHeight(height)
        layout.addWidget(self.editor)

    def _copy_code(self) -> None:
        QApplication.clipboard().setText(self._code)
        self.copy_btn.setText("Copied ✓")
        QTimer.singleShot(1500, lambda: self.copy_btn.setText("Copy Code"))


class MessageBubble(QWidget):
    """Distinct User, Assistant, or System message card with streaming, Markdown, code copy, retry & TTS."""

    copy_requested = Signal(str)
    speak_requested = Signal(str)
    retry_requested = Signal(str)

    def __init__(
        self,
        role: str,
        content: str = "",
        timestamp: Optional[str] = None,
        prompt_for_retry: str = "",
        permission_level: Optional[str] = None,
        streaming: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.role = role
        self._raw_content = content
        self._prompt_for_retry = prompt_for_retry
        self._timestamp = timestamp or datetime.now().strftime("%H:%M")
        self._permission_level = permission_level
        self._streaming = streaming
        self._browsers: list[QTextBrowser] = []

        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 5, 16, 5)
        outer.setSpacing(0)

        self.card = QFrame()
        self.card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        if role == "user":
            self.card.setObjectName("userBubble")
            outer.addStretch(1)
            outer.addWidget(self.card, 4)
        elif role == "system":
            self.card.setObjectName("systemBubble")
            outer.addWidget(self.card, 1)
        else:
            self.card.setObjectName("assistantBubble")
            outer.addWidget(self.card, 5)
            outer.addStretch(1)

        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(14, 10, 14, 10)
        self.card_layout.setSpacing(6)

        # Header row: role badge + permission tag + timestamp
        header = QHBoxLayout()
        header.setSpacing(8)
        role_title = {"user": "YOU", "assistant": "JARVIS", "system": "SYSTEM"}.get(role, role.upper())
        self.role_label = QLabel(role_title)
        role_color = {"user": "#38BDF8", "assistant": "#22D3EE", "system": "#94A3B8"}.get(role, "#E2E8F0")
        self.role_label.setStyleSheet(f"color:{role_color};font-weight:700;font-size:11px;letter-spacing:1px;")
        header.addWidget(self.role_label)

        if permission_level:
            self.perm_badge = QLabel(permission_level.upper())
            perm_colors = {
                "safe": ("#34D399", "rgba(16,185,129,0.14)"),
                "confirmation": ("#FBBF24", "rgba(245,158,11,0.15)"),
                "confirm": ("#FBBF24", "rgba(245,158,11,0.15)"),
                "restricted": ("#F87171", "rgba(239,68,68,0.16)"),
            }
            fg, bg = perm_colors.get(permission_level.lower(), ("#38BDF8", "rgba(6,182,212,0.15)"))
            self.perm_badge.setStyleSheet(
                f"color:{fg};background:{bg};border-radius:6px;padding:1px 7px;font-size:10px;font-weight:700;"
            )
            header.addWidget(self.perm_badge)
        else:
            self.perm_badge = None

        header.addStretch()

        self.time_label = QLabel(self._format_timestamp(self._timestamp))
        self.time_label.setStyleSheet("color:#64748B;font-size:11px;")
        header.addWidget(self.time_label)
        self.card_layout.addLayout(header)

        # Body container
        self.body_container = QWidget()
        self.body_container.setStyleSheet("background:transparent;")
        self.body_layout = QVBoxLayout(self.body_container)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(8)
        self.card_layout.addWidget(self.body_container)

        # Streaming live label (used while tokens arrive)
        self._stream_label: Optional[QLabel] = None
        if streaming:
            self._stream_label = QLabel(content or "Thinking…")
            self._stream_label.setWordWrap(True)
            self._stream_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self._stream_label.setStyleSheet("color:#E2E8F0;line-height:1.5;")
            self.body_layout.addWidget(self._stream_label)
        else:
            self._render_full_content(content)

        # Action footer (for user/assistant messages)
        if role in ("assistant", "user"):
            footer = QHBoxLayout()
            footer.setSpacing(4)
            footer.setContentsMargins(0, 2, 0, 0)

            self.copy_btn = QPushButton("Copy")
            self.copy_btn.setObjectName("tinyActionBtn")
            self.copy_btn.setCursor(Qt.PointingHandCursor)
            self.copy_btn.clicked.connect(self._on_copy)
            footer.addWidget(self.copy_btn)

            if role == "assistant":
                self.speak_btn = QPushButton("Speak")
                self.speak_btn.setObjectName("tinyActionBtn")
                self.speak_btn.setCursor(Qt.PointingHandCursor)
                self.speak_btn.clicked.connect(lambda: self.speak_requested.emit(self._raw_content))
                footer.addWidget(self.speak_btn)

                if prompt_for_retry:
                    self.retry_btn = QPushButton("Retry")
                    self.retry_btn.setObjectName("tinyActionBtn")
                    self.retry_btn.setCursor(Qt.PointingHandCursor)
                    self.retry_btn.clicked.connect(lambda: self.retry_requested.emit(self._prompt_for_retry))
                    footer.addWidget(self.retry_btn)

            footer.addStretch()
            self.card_layout.addLayout(footer)

    @staticmethod
    def _format_timestamp(ts: str) -> str:
        if "T" in ts:
            try:
                return datetime.fromisoformat(ts).strftime("%H:%M")
            except Exception:
                return ts[-8:-3] if len(ts) >= 8 else ts
        return ts

    def append_token(self, token: str) -> None:
        """Append a streamed token smoothly without re-parsing full markdown per token."""
        if not self._raw_content or self._raw_content == "Thinking…":
            self._raw_content = token
        else:
            self._raw_content += token
        if self._stream_label is not None:
            self._stream_label.setText(self._raw_content)

    def finalize_content(self, full_text: str, permission_level: Optional[str] = None) -> None:
        """Finalize streamed response into rich Markdown + copyable code blocks."""
        self._streaming = False
        self._raw_content = full_text
        if permission_level and self.perm_badge is None:
            self._permission_level = permission_level
        self._clear_body()
        self._render_full_content(full_text)

    def _clear_body(self) -> None:
        self._stream_label = None
        self._browsers.clear()
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render_full_content(self, content: str) -> None:
        """Split fenced code blocks into CodeBlockWidgets and render prose as Markdown HTML."""
        pos = 0
        for match in _CODE_FENCE_RE.finditer(content):
            before = content[pos : match.start()].strip()
            if before:
                self._add_markdown_browser(before)
            lang = match.group(1).strip()
            code = match.group(2)
            self.body_layout.addWidget(CodeBlockWidget(code, lang))
            pos = match.end()

        tail = content[pos:].strip()
        if tail or pos == 0:
            self._add_markdown_browser(tail if tail else content)

    def _add_markdown_browser(self, text: str) -> None:
        browser = QTextBrowser()
        browser.setObjectName("messageBody")
        browser.setOpenExternalLinks(True)
        browser.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        browser.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        browser.setFrameShape(QFrame.NoFrame)
        browser.setHtml(_inline_markdown_to_html(text))
        browser.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        browser.document().setDocumentMargin(2)
        browser.document().documentLayout().documentSizeChanged.connect(
            lambda _sz, b=browser: _auto_fit_browser(b)
        )
        self._browsers.append(browser)
        self.body_layout.addWidget(browser)
        QTimer.singleShot(0, lambda b=browser: _auto_fit_browser(b))
        QTimer.singleShot(60, lambda b=browser: _auto_fit_browser(b))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        for b in self._browsers:
            _auto_fit_browser(b)

    def _on_copy(self) -> None:
        QApplication.clipboard().setText(self._raw_content)
        self.copy_btn.setText("Copied ✓")
        self.copy_requested.emit(self._raw_content)
        QTimer.singleShot(1400, lambda: self.copy_btn.setText("Copy"))


class WelcomeScreen(QWidget):
    """Premium welcome screen with greeting and interactive example prompt cards."""

    prompt_selected = Signal(str)

    EXAMPLE_PROMPTS = [
        ("Explain a programming concept", "Async/await, algorithms, or debugging help", "Explain Python async/await with a concise, practical code example."),
        ("Open an application", "Launch Safari, Chrome, VS Code, or Calculator", "Open Calculator"),
        ("Check system performance", "Inspect live CPU, RAM, disk, and battery", "Check my current system performance including CPU, RAM, disk, and battery."),
        ("Help me manage my tasks", "Organize and prioritize your daily work", "Help me organize my top 5 daily software engineering tasks into a prioritized checklist."),
        ("Search my approved files", "Browse or search inside approved folders", "List files in my Documents folder"),
    ]

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("chatCanvas")

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setContentsMargins(40, 32, 40, 28)
        layout.setSpacing(14)

        self.orb = ReactorWidget(diameter=86)
        layout.addWidget(self.orb, alignment=Qt.AlignCenter)

        self.greeting_label = QLabel(self._time_greeting())
        self.greeting_label.setObjectName("welcomeGreeting")
        self.greeting_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.greeting_label)

        self.subtitle_label = QLabel(
            "Hello. I'm JARVIS, your personal AI assistant. How can I help you today?"
        )
        self.subtitle_label.setObjectName("welcomeSub")
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.subtitle_label)

        layout.addSpacing(12)

        # Prompt grid
        grid_container = QWidget()
        grid_container.setMaximumWidth(680)
        grid = QGridLayout(grid_container)
        grid.setSpacing(10)
        grid.setContentsMargins(0, 0, 0, 0)

        for idx, (title, subtitle, prompt_text) in enumerate(self.EXAMPLE_PROMPTS):
            btn = QPushButton(f"{title}\n{subtitle}")
            btn.setObjectName("promptCard")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(60)
            btn.clicked.connect(lambda _=False, p=prompt_text: self.prompt_selected.emit(p))
            row = idx // 2
            col = idx % 2
            if idx == len(self.EXAMPLE_PROMPTS) - 1 and len(self.EXAMPLE_PROMPTS) % 2 == 1:
                grid.addWidget(btn, row, 0, 1, 2)
            else:
                grid.addWidget(btn, row, col)

        layout.addWidget(grid_container, alignment=Qt.AlignCenter)
        layout.addStretch(1)

    @staticmethod
    def _time_greeting() -> str:
        hour = datetime.now().hour
        if 5 <= hour < 12:
            return "Good morning. I'm JARVIS."
        elif 12 <= hour < 17:
            return "Good afternoon. I'm JARVIS."
        return "Good evening. I'm JARVIS."

    def set_animations_enabled(self, enabled: bool) -> None:
        self.orb.set_animations_enabled(enabled)


class ChatTextEdit(QPlainTextEdit):
    """Multiline chat input: Enter sends, Shift+Enter inserts newline."""

    submit_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("chatInput")
        self.setPlaceholderText("Message JARVIS…  (Enter to send · Shift+Enter for newline · Ctrl+L for voice)")
        self.setFixedHeight(46)
        self.textChanged.connect(self._adjust_height)

    def _adjust_height(self) -> None:
        doc_lines = max(1, self.document().blockCount())
        target = min(124, max(46, doc_lines * 22 + 20))
        self.setFixedHeight(target)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & Qt.ShiftModifier:
                super().keyPressEvent(event)
            else:
                event.accept()
                self.submit_requested.emit()
            return
        super().keyPressEvent(event)


class VoiceDockWidget(QFrame):
    """Dedicated voice interaction area with mic button, animated waveform, state, device, and honest feedback."""

    mic_toggled = Signal()
    stop_tts_requested = Signal()

    STATE_STYLES = {
        "IDLE": ("#94A3B8", "#16223A", "#243658"),
        "LISTENING": ("#FCA5A5", "rgba(239,68,68,0.18)", "#EF4444"),
        "PROCESSING": ("#FCD34D", "rgba(245,158,11,0.18)", "#F59E0B"),
        "RESPONDING": ("#60A5FA", "rgba(59,130,246,0.18)", "#3B82F6"),
        "SPEAKING": ("#6EE7B7", "rgba(16,185,129,0.18)", "#10B981"),
        "ERROR": ("#F87171", "rgba(239,68,68,0.18)", "#EF4444"),
    }

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("voiceDock")
        self._state = "IDLE"

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(12)

        # Large circular microphone button
        self.mic_btn = QPushButton("🎙")
        self.mic_btn.setObjectName("micHeroButton")
        self.mic_btn.setFixedSize(52, 52)
        self.mic_btn.setCursor(Qt.PointingHandCursor)
        self.mic_btn.setToolTip("Click or press Ctrl+L to start/stop voice capture")
        self.mic_btn.clicked.connect(self.mic_toggled.emit)
        top_row.addWidget(self.mic_btn)

        # Center waveform + info
        mid = QVBoxLayout()
        mid.setSpacing(4)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)

        self.state_badge = QLabel("IDLE")
        self.state_badge.setObjectName("voiceStateBadge")
        meta_row.addWidget(self.state_badge)

        self.device_label = QLabel("Mic: Detecting…")
        self.device_label.setObjectName("mutedLabel")
        meta_row.addWidget(self.device_label)
        meta_row.addStretch()

        self.ptt_hint = QLabel("Ctrl+L Push-to-Talk · Esc Cancel")
        self.ptt_hint.setStyleSheet("color:#64748B;font-size:11px;")
        meta_row.addWidget(self.ptt_hint)
        mid.addLayout(meta_row)

        self.waveform = WaveformWidget()
        mid.addWidget(self.waveform)
        top_row.addLayout(mid, 1)

        # Stop Speaking button
        self.stop_tts_btn = QPushButton("Stop\nAudio")
        self.stop_tts_btn.setObjectName("dangerButton")
        self.stop_tts_btn.setFixedSize(68, 50)
        self.stop_tts_btn.setCursor(Qt.PointingHandCursor)
        self.stop_tts_btn.setVisible(False)
        self.stop_tts_btn.clicked.connect(self.stop_tts_requested.emit)
        top_row.addWidget(self.stop_tts_btn)

        root.addLayout(top_row)

        # Honest recognized speech / voice error bar
        self.feedback_label = QLabel("")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setVisible(False)
        root.addWidget(self.feedback_label)

    def set_state(self, state: str) -> None:
        s = state.upper()
        if s not in self.STATE_STYLES:
            s = "IDLE"
        self._state = s
        fg, bg, border = self.STATE_STYLES[s]
        self.state_badge.setText(s)
        self.state_badge.setStyleSheet(
            f"color:{fg};background:{bg};border:1px solid {border};"
            f"border-radius:9px;padding:2px 10px;font-size:11px;font-weight:700;letter-spacing:0.8px;"
        )

        self.mic_btn.setProperty("state", s.lower())
        if s == "LISTENING":
            self.mic_btn.setText("⏹")
        elif s == "PROCESSING":
            self.mic_btn.setText("⋯")
        elif s == "SPEAKING":
            self.mic_btn.setText("🔊")
        else:
            self.mic_btn.setText("🎙")
        self.mic_btn.style().unpolish(self.mic_btn)
        self.mic_btn.style().polish(self.mic_btn)

        self.waveform.set_mode(s.lower())
        self.stop_tts_btn.setVisible(s == "SPEAKING")

    def set_device_info(self, text: str) -> None:
        self.device_label.setText(text)

    def set_audio_level(self, level: float) -> None:
        self.waveform.set_level(level)

    def set_recognized_text(self, text: str) -> None:
        self.feedback_label.setText(f'Recognized speech: "{text}"')
        self.feedback_label.setStyleSheet("color:#34D399;font-size:12px;")
        self.feedback_label.setVisible(True)

    def set_voice_error(self, message: str) -> None:
        self.feedback_label.setText(f"Voice notice: {message}")
        self.feedback_label.setStyleSheet("color:#FBBF24;font-size:12px;")
        self.feedback_label.setVisible(True)

    def clear_feedback(self) -> None:
        self.feedback_label.setText("")
        self.feedback_label.setVisible(False)


class ToastBanner(QFrame):
    """Non-intrusive status notification strip."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("toastBanner")
        self.setVisible(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(10)

        self.dot = QLabel("●")
        layout.addWidget(self.dot)

        self.msg_label = QLabel("")
        self.msg_label.setWordWrap(True)
        layout.addWidget(self.msg_label, 1)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("tinyActionBtn")
        close_btn.setFixedSize(22, 22)
        close_btn.clicked.connect(self.hide)
        layout.addWidget(close_btn)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_toast(self, message: str, level: str = "info", duration_ms: int = 3800) -> None:
        colors = {
            "info": "#22D3EE",
            "success": "#34D399",
            "warning": "#FBBF24",
            "error": "#F87171",
        }
        c = colors.get(level, "#22D3EE")
        self.dot.setStyleSheet(f"color:{c};font-size:12px;")
        self.msg_label.setText(message)
        self.show()
        self._hide_timer.start(duration_ms)


class PermissionConfirmDialog(QDialog):
    """Clear modal confirmation dialog for Level 2 (CONFIRM) backend-authorized actions."""

    def __init__(self, command: str, args: dict, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("JARVIS Security Confirmation")
        self.setModal(True)
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        badge = QLabel("LEVEL 2 · CONFIRMATION REQUIRED")
        badge.setStyleSheet(
            "color:#FBBF24;background:rgba(245,158,11,0.16);border:1px solid rgba(251,191,36,0.4);"
            "border-radius:8px;padding:4px 10px;font-size:11px;font-weight:700;"
        )
        layout.addWidget(badge, alignment=Qt.AlignLeft)

        title = QLabel(f"Approve action: {command}")
        title.setStyleSheet("font-size:16px;font-weight:700;color:#F8FAFC;")
        layout.addWidget(title)

        desc = QLabel(
            "JARVIS's backend permission manager requires your explicit approval before running this action:"
        )
        desc.setWordWrap(True)
        desc.setObjectName("mutedLabel")
        layout.addWidget(desc)

        details_card = QFrame()
        details_card.setObjectName("glassCard")
        d_layout = QVBoxLayout(details_card)
        d_layout.setContentsMargins(12, 10, 12, 10)
        arg_lines = [f"{k}: {v}" for k, v in (args or {}).items()] or ["(no arguments)"]
        details_lbl = QLabel("\n".join(arg_lines))
        details_lbl.setWordWrap(True)
        details_lbl.setObjectName("monoText")
        d_layout.addWidget(details_lbl)
        layout.addWidget(details_card)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        approve_btn = QPushButton("Approve & Execute")
        approve_btn.setObjectName("primaryButton")
        approve_btn.clicked.connect(self.accept)
        btn_row.addWidget(approve_btn)
        layout.addLayout(btn_row)
