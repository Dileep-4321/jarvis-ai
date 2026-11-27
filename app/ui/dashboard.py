"""JARVIS V3 Command Center - Voice-First Iron Man-Style Desktop AI Assistant"""
import os
import sys
from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFrame,
    QLabel,
    QPushButton,
    QLineEdit,
    QScrollArea,
    QStackedWidget,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QMessageBox,
)

from app.core.config import get_settings
from app.core.brain import ChatMessage
from app.core.assistant import get_assistant, AssistantResponse
from app.core.command_router import CommandResult
from app.core.planner import ActionStep
from app.memory.conversation import get_conversation_manager
from app.memory.database import ConversationSession
from app.voice.audio_manager import get_audio_manager
from app.voice.listener import get_voice_listener, ListenerState, VoiceCommand
from app.voice.wake_word import WakeWordResult
from app.voice.text_to_speech import get_text_to_speech
from app.automation.system_monitor import get_system_monitor
from app.ui.async_bridge import AsyncBridge
from app.ui.theme import build_stylesheet
from app.ui.reactor import ReactorState
from app.ui.chat_widgets import (
    MessageBubble,
    WelcomeScreen,
    ChatTextEdit,
    VoiceDockWidget,
    ToastBanner,
    PermissionConfirmDialog,
)
from app.ui.command_center import (
    CommandCenterView,
    SystemControlPanel,
    FileAssistantPanel,
    BrowserAssistantPanel,
    PersonalAssistantPanel,
)
from app.ui.settings import SettingsScreen
from app.utils.logger import get_logger

logger = get_logger(__name__)


class SessionRowWidget(QWidget):
    """Conversation history row with bookmark star and delete button."""

    toggle_saved = Signal(str, bool)
    delete_requested = Signal(str, str)

    def __init__(self, session: ConversationSession, is_active: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.session = session

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 8, 6)
        layout.setSpacing(6)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        title_lbl = QLabel(session.title)
        title_lbl.setStyleSheet(f"color:{'#22D3EE' if is_active else '#E2E8F0'};font-weight:600;font-size:12px;")
        text_col.addWidget(title_lbl)

        meta_lbl = QLabel(f"{session.message_count} msg{'s' if session.message_count != 1 else ''}")
        meta_lbl.setStyleSheet("color:#64748B;font-size:10px;")
        text_col.addWidget(meta_lbl)
        layout.addLayout(text_col, 1)

        star_btn = QPushButton("★" if session.saved else "☆")
        star_btn.setObjectName("tinyActionBtn")
        star_btn.setFixedSize(24, 24)
        if session.saved:
            star_btn.setStyleSheet("color:#FBBF24;background:transparent;border:none;font-size:13px;")
        star_btn.clicked.connect(lambda: self.toggle_saved.emit(session.session_id, not session.saved))
        layout.addWidget(star_btn)

        del_btn = QPushButton("✕")
        del_btn.setObjectName("tinyActionBtn")
        del_btn.setFixedSize(22, 22)
        del_btn.clicked.connect(lambda: self.delete_requested.emit(session.session_id, session.title))
        layout.addWidget(del_btn)


class SystemInfoPanel(QFrame):
    """Right-hand Command Center Telemetry, Live Action Activity Feed, Active Apps & Services panel."""

    toggle_tts_requested = Signal(bool)
    retry_ollama_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("rightPanel")
        self.setFixedWidth(292)
        self.system_monitor = get_system_monitor()
        self._activity_entries: list[str] = []
        self._setup_ui()

        self._metrics_timer = QTimer(self)
        self._metrics_timer.timeout.connect(self.refresh_system_metrics)
        self._metrics_timer.start(3000)
        QTimer.singleShot(150, self.refresh_system_metrics)

    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        hdr = QLabel("COMMAND TELEMETRY")
        hdr.setObjectName("sectionHeader")
        outer.addWidget(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setObjectName("rightInfoViewport")
        scroll.setStyleSheet(
            "QScrollArea { background:transparent; border:none; } "
            "QWidget#rightInfoViewport { background:transparent; }"
        )
        content = QWidget()
        content.setObjectName("rightInfoContent")
        content.setStyleSheet("QWidget#rightInfoContent { background:transparent; }")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(10)

        # 1. Real System Telemetry Card
        perf_card = QFrame()
        perf_card.setObjectName("metricCard")
        pl = QVBoxLayout(perf_card)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.setSpacing(8)
        self.cpu_val, self.cpu_bar = self._add_metric_row(pl, "CPU Usage")
        self.ram_val, self.ram_bar = self._add_metric_row(pl, "Memory (RAM)")
        self.disk_val, self.disk_bar = self._add_metric_row(pl, "Disk Space")
        self.bat_val, self.bat_bar = self._add_metric_row(pl, "Battery")
        layout.addWidget(perf_card)

        # 2. Live Action Execution Activity Feed
        act_hdr = QLabel("ACTION EXECUTION PLAN")
        act_hdr.setObjectName("sectionHeader")
        layout.addWidget(act_hdr)

        act_card = QFrame()
        act_card.setObjectName("statusCard")
        al = QVBoxLayout(act_card)
        al.setContentsMargins(12, 10, 12, 10)
        al.setSpacing(6)
        self.activity_label = QLabel("Standing by. Speak or run a command to see live execution steps.")
        self.activity_label.setWordWrap(True)
        self.activity_label.setStyleSheet("color:#94A3B8;font-size:11px;line-height:1.4;")
        al.addWidget(self.activity_label)
        layout.addWidget(act_card)

        # 3. Active Applications & Tasks Card
        apps_hdr = QLabel("ACTIVE APPLICATIONS & TASKS")
        apps_hdr.setObjectName("sectionHeader")
        layout.addWidget(apps_hdr)

        apps_card = QFrame()
        apps_card.setObjectName("statusCard")
        apl = QVBoxLayout(apps_card)
        apl.setContentsMargins(12, 10, 12, 10)
        apl.setSpacing(6)
        self.tasks_row = self._add_kv_row(apl, "Pending Reminders", "0")
        self.active_apps_label = QLabel("Scanning running applications…")
        self.active_apps_label.setWordWrap(True)
        self.active_apps_label.setStyleSheet("color:#CBD5E1;font-size:11px;line-height:1.35;")
        apl.addWidget(self.active_apps_label)
        layout.addWidget(apps_card)

        # 4. Assistant Services Card
        svc_hdr = QLabel("AI & VOICE SERVICES")
        svc_hdr.setObjectName("sectionHeader")
        layout.addWidget(svc_hdr)

        svc_card = QFrame()
        svc_card.setObjectName("statusCard")
        sl = QVBoxLayout(svc_card)
        sl.setContentsMargins(12, 10, 12, 10)
        sl.setSpacing(6)

        self.ollama_row = self._add_kv_row(sl, "Ollama", "Checking…")
        self.model_row = self._add_kv_row(sl, "AI Model", "llama3.2:3b")
        self.backend_row = self._add_kv_row(sl, "State", "Initializing")
        self.mic_row = self._add_kv_row(sl, "Microphone", "OFF")
        self.tts_row = self._add_kv_row(sl, "Voice Output", "Checking…")

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.retry_btn = QPushButton("Retry AI")
        self.retry_btn.setObjectName("tinyActionBtn")
        self.retry_btn.setCursor(Qt.PointingHandCursor)
        self.retry_btn.clicked.connect(self.retry_ollama_requested.emit)
        btn_row.addWidget(self.retry_btn)

        self.tts_toggle_btn = QPushButton("Voice: ON")
        self.tts_toggle_btn.setObjectName("tinyActionBtn")
        self.tts_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.tts_toggle_btn.setCheckable(True)
        self.tts_toggle_btn.setChecked(True)
        self.tts_toggle_btn.clicked.connect(lambda checked: self.toggle_tts_requested.emit(checked))
        btn_row.addWidget(self.tts_toggle_btn)
        sl.addLayout(btn_row)
        layout.addWidget(svc_card)

        # 5. Security Guardrails
        sec_card = QFrame()
        sec_card.setObjectName("statusCard")
        secl = QVBoxLayout(sec_card)
        secl.setContentsMargins(12, 8, 12, 8)
        secl.setSpacing(4)
        secl.addWidget(self._make_tier_line("● SAFE", "Telemetry, apps, search", "#34D399"))
        secl.addWidget(self._make_tier_line("● CONFIRM", "File writes, app close", "#FBBF24"))
        secl.addWidget(self._make_tier_line("● RESTRICTED", "Deletes, shell, NEXORA", "#F87171"))
        layout.addWidget(sec_card)

        layout.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

    @staticmethod
    def _add_metric_row(parent_layout: QVBoxLayout, label: str) -> tuple[QLabel, QProgressBar]:
        box = QVBoxLayout()
        box.setSpacing(3)
        top = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setObjectName("metricCaption")
        val = QLabel("—")
        val.setStyleSheet(
            "font-family:'SF Mono',Menlo,monospace;font-size:12px;font-weight:700;color:#22D3EE;"
        )
        top.addWidget(lbl)
        top.addStretch()
        top.addWidget(val)
        box.addLayout(top)

        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setFixedHeight(5)
        box.addWidget(bar)
        parent_layout.addLayout(box)
        return val, bar

    @staticmethod
    def _add_kv_row(parent_layout: QVBoxLayout, key: str, value: str) -> QLabel:
        row = QHBoxLayout()
        k = QLabel(key)
        k.setObjectName("metricCaption")
        v = QLabel(value)
        v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        v.setWordWrap(True)
        v.setStyleSheet("color:#E2E8F0;font-size:11px;font-weight:600;")
        row.addWidget(k)
        row.addWidget(v, 1)
        parent_layout.addLayout(row)
        return v

    @staticmethod
    def _make_tier_line(tag: str, desc: str, color: str) -> QLabel:
        lbl = QLabel(f'<span style="color:{color};font-weight:700;">{tag}</span> · <span style="color:#94A3B8;">{desc}</span>')
        lbl.setTextFormat(Qt.RichText)
        lbl.setStyleSheet("font-size:11px;")
        return lbl

    def refresh_system_metrics(self) -> None:
        if not self.isVisible():
            return
        try:
            snap = self.system_monitor.get_snapshot_fast()
            cpu = snap["cpu_percent"]
            self.cpu_val.setText(f"{cpu:.0f}%")
            self.cpu_bar.setValue(int(min(100, max(0, cpu))))

            ram_pct = snap["ram_percent"]
            self.ram_val.setText(f"{snap['ram_used_gb']:.1f}/{snap['ram_total_gb']:.0f} GB ({ram_pct:.0f}%)")
            self.ram_bar.setValue(int(min(100, max(0, ram_pct))))

            disk_pct = snap["disk_percent"]
            self.disk_val.setText(f"{snap['disk_free_gb']:.0f} GB free ({disk_pct:.0f}%)")
            self.disk_bar.setValue(int(min(100, max(0, disk_pct))))

            bat = snap["battery_percent"]
            if bat is not None:
                chg = " ⚡" if snap["battery_charging"] else ""
                self.bat_val.setText(f"{bat:.0f}%{chg}")
                self.bat_bar.setValue(int(min(100, max(0, bat))))
            else:
                self.bat_val.setText("AC / N/A")
                self.bat_bar.setValue(0)
        except Exception as e:
            logger.debug(f"Telemetry refresh error: {e}")

    def clear_action_plan(self) -> None:
        self._activity_entries = []
        self.activity_label.setText("Planning action…")

    def update_action_step(self, step: ActionStep) -> None:
        icons = {
            "pending": "○",
            "running": "⏳",
            "done": "✓",
            "needs_confirmation": "⚠",
            "blocked": "⛔",
            "failed": "✕",
        }
        colors = {
            "running": "#38BDF8",
            "done": "#34D399",
            "needs_confirmation": "#FBBF24",
            "blocked": "#F87171",
            "failed": "#F87171",
        }
        ic = icons.get(step.status, "•")
        col = colors.get(step.status, "#CBD5E1")
        line = f'<span style="color:{col};font-weight:700;">{ic} Step {step.step_id}:</span> {step.title}'
        if step.status in ("done", "failed", "blocked", "needs_confirmation") and step.result_message:
            short = step.result_message.replace("\n", " ")[:72]
            line += f'<br><span style="color:#64748B;">&nbsp;&nbsp;&nbsp;{short}</span>'

        idx = step.step_id - 1
        while len(self._activity_entries) <= idx:
            self._activity_entries.append("")
        self._activity_entries[idx] = line
        self.activity_label.setTextFormat(Qt.RichText)
        self.activity_label.setText("<br>".join(e for e in self._activity_entries if e))

    def update_active_apps(self, apps: list[str]) -> None:
        if apps:
            shown = ", ".join(apps[:8])
            if len(apps) > 8:
                shown += f" +{len(apps) - 8} more"
            self.active_apps_label.setText(shown)
        else:
            self.active_apps_label.setText("No GUI apps reported")

    def update_reminders_count(self, count: int) -> None:
        self.tasks_row.setText(str(count))

    def update_service_status(
        self,
        ollama_connected: Optional[bool] = None,
        model_name: Optional[str] = None,
        backend_text: Optional[str] = None,
        mic_text: Optional[str] = None,
        tts_text: Optional[str] = None,
        tts_enabled: Optional[bool] = None,
    ) -> None:
        if ollama_connected is not None:
            self.ollama_row.setText("Online" if ollama_connected else "Offline")
            self.ollama_row.setStyleSheet(
                f"color:{'#34D399' if ollama_connected else '#F87171'};font-size:11px;font-weight:700;"
            )
        if model_name is not None:
            self.model_row.setText(model_name)
        if backend_text is not None:
            self.backend_row.setText(backend_text)
        if mic_text is not None:
            self.mic_row.setText(mic_text)
        if tts_text is not None:
            self.tts_row.setText(tts_text)
        if tts_enabled is not None:
            self.tts_toggle_btn.blockSignals(True)
            self.tts_toggle_btn.setChecked(tts_enabled)
            self.tts_toggle_btn.setText("Voice: ON" if tts_enabled else "Voice: OFF")
            self.tts_toggle_btn.blockSignals(False)

    def stop_polling(self) -> None:
        self._metrics_timer.stop()


class JarvisDashboard(QMainWindow):
    """JARVIS V3 Iron Man Command Center Window."""

    PAGE_COMMAND_CENTER = 0
    PAGE_CHAT = 1
    PAGE_SYSTEM_CONTROL = 2
    PAGE_FILE_ASSISTANT = 3
    PAGE_BROWSER_ASSISTANT = 4
    PAGE_PERSONAL_ASSISTANT = 5
    PAGE_SETTINGS = 6

    def __init__(self):
        super().__init__()
        self.settings = get_settings()
        self.setWindowTitle(f"{self.settings.app_name} — Command Center")
        self.resize(self.settings.ui_window_width, self.settings.ui_window_height)
        self.setMinimumSize(1040, 700)

        # Core backend services
        self.assistant = get_assistant()
        self.conv_manager = get_conversation_manager()
        self.audio_manager = get_audio_manager()
        self.voice_listener = get_voice_listener()
        self.tts = get_text_to_speech()
        self.system_monitor = get_system_monitor()

        # Single persistent background asyncio loop bridge
        self.bridge = AsyncBridge(self)

        # Runtime state
        self._ollama_online = False
        self._is_generating = False
        self._is_listening = False
        self._wake_mode_active = False
        self._is_speaking = False
        self._saved_filter_only = False
        self._current_session_saved = False
        self._current_streaming_bubble: Optional[MessageBubble] = None
        self._sessions_cache: list[ConversationSession] = []
        self._init_future = None
        self._closing = False
        self._greeted = False

        self._setup_ui()
        self._setup_shortcuts()
        self._apply_theme()
        self._wire_voice_callbacks()

        if self.settings.ui_sidebar_collapsed:
            self.left_sidebar.setVisible(False)
        if self.settings.ui_right_panel_collapsed:
            self.right_panel.setVisible(False)

        self._init_timer = QTimer(self)
        self._init_timer.setSingleShot(True)
        self._init_timer.timeout.connect(self._initialize_backend)
        self._init_timer.start(80)

        # Gentle 12s timer to refresh active macOS apps without blocking UI
        self._apps_timer = QTimer(self)
        self._apps_timer.timeout.connect(self._refresh_active_apps)
        self._apps_timer.start(12000)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _setup_ui(self) -> None:
        root = QWidget()
        root.setObjectName("rootWindow")
        self.setCentralWidget(root)

        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # A. LEFT SIDEBAR
        self.left_sidebar = self._build_left_sidebar()
        root_layout.addWidget(self.left_sidebar)

        # B. CENTER COMMAND WORKSPACE
        self.center_container = self._build_center_area()
        root_layout.addWidget(self.center_container, 1)

        # C. RIGHT TELEMETRY & ACTIVITY PANEL
        self.right_panel = SystemInfoPanel()
        self.right_panel.retry_ollama_requested.connect(self._retry_ollama_connection)
        self.right_panel.toggle_tts_requested.connect(self._on_quick_toggle_tts)
        root_layout.addWidget(self.right_panel)

    def _build_left_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("leftSidebar")
        sidebar.setFixedWidth(264)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Brand Header
        brand_row = QHBoxLayout()
        brand_col = QVBoxLayout()
        brand_col.setSpacing(1)
        self.brand_title = QLabel("J.A.R.V.I.S")
        self.brand_title.setObjectName("brandTitle")
        brand_sub = QLabel("COMMAND CENTER V3")
        brand_sub.setObjectName("brandSubtitle")
        brand_col.addWidget(self.brand_title)
        brand_col.addWidget(brand_sub)
        brand_row.addLayout(brand_col)
        brand_row.addStretch()

        self.sidebar_status_pill = QLabel("● INIT")
        self.sidebar_status_pill.setObjectName("statusPillOffline")
        brand_row.addWidget(self.sidebar_status_pill, alignment=Qt.AlignTop)
        layout.addLayout(brand_row)

        # Dedicated V3 Panel Navigation
        nav_hdr = QLabel("SYSTEM PANELS")
        nav_hdr.setObjectName("sectionHeader")
        layout.addWidget(nav_hdr)

        self._nav_buttons: dict[int, QPushButton] = {}
        nav_specs = [
            (self.PAGE_COMMAND_CENTER, "◎  Command Center"),
            (self.PAGE_CHAT, "💬  Chat Transcript"),
            (self.PAGE_SYSTEM_CONTROL, "⚡  System Control"),
            (self.PAGE_FILE_ASSISTANT, "📁  File Assistant"),
            (self.PAGE_BROWSER_ASSISTANT, "🌐  Browser Assistant"),
            (self.PAGE_PERSONAL_ASSISTANT, "📋  Personal Assistant"),
            (self.PAGE_SETTINGS, "⚙  Settings && Security"),
        ]
        for page_idx, label in nav_specs:
            btn = QPushButton(label)
            btn.setObjectName("navButton")
            btn.setProperty("active", "true" if page_idx == self.PAGE_COMMAND_CENTER else "false")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, idx=page_idx: self._switch_page(idx))
            layout.addWidget(btn)
            self._nav_buttons[page_idx] = btn

        # Divider
        div = QFrame()
        div.setFixedHeight(1)
        div.setStyleSheet("background-color:#1B2740;")
        layout.addWidget(div)

        # New Session + Conversation History
        hist_top = QHBoxLayout()
        hist_hdr = QLabel("CONVERSATIONS")
        hist_hdr.setObjectName("sectionHeader")
        hist_top.addWidget(hist_hdr)
        hist_top.addStretch()
        self.new_chat_btn = QPushButton("＋ New")
        self.new_chat_btn.setObjectName("tinyActionBtn")
        self.new_chat_btn.setCursor(Qt.PointingHandCursor)
        self.new_chat_btn.clicked.connect(self._start_new_chat)
        hist_top.addWidget(self.new_chat_btn)
        layout.addLayout(hist_top)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search history…")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(lambda _t: self._refresh_session_list())
        layout.addWidget(self.search_input)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(4)
        self.all_hist_btn = QPushButton("All")
        self.all_hist_btn.setObjectName("navButton")
        self.all_hist_btn.setProperty("active", "true")
        self.all_hist_btn.setCursor(Qt.PointingHandCursor)
        self.all_hist_btn.clicked.connect(lambda: self._set_history_filter(False))

        self.saved_hist_btn = QPushButton("★ Saved")
        self.saved_hist_btn.setObjectName("navButton")
        self.saved_hist_btn.setProperty("active", "false")
        self.saved_hist_btn.setCursor(Qt.PointingHandCursor)
        self.saved_hist_btn.clicked.connect(lambda: self._set_history_filter(True))
        filter_row.addWidget(self.all_hist_btn, 1)
        filter_row.addWidget(self.saved_hist_btn, 1)
        layout.addLayout(filter_row)

        self.history_list = QListWidget()
        self.history_list.setObjectName("historyList")
        self.history_list.setSpacing(2)
        self.history_list.itemClicked.connect(self._on_history_item_clicked)
        layout.addWidget(self.history_list, 1)

        # Recent Commands quick re-run
        rec_hdr = QLabel("RECENT COMMANDS")
        rec_hdr.setObjectName("sectionHeader")
        layout.addWidget(rec_hdr)

        self.recent_cmds_list = QListWidget()
        self.recent_cmds_list.setObjectName("historyList")
        self.recent_cmds_list.setMaximumHeight(92)
        self.recent_cmds_list.itemClicked.connect(lambda it: self._send_user_message(it.text().strip("› ")))
        layout.addWidget(self.recent_cmds_list)

        return sidebar

    def _build_center_area(self) -> QWidget:
        center = QWidget()
        layout = QVBoxLayout(center)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Top HUD Bar
        top_bar = QFrame()
        top_bar.setObjectName("topBar")
        top_bar.setFixedHeight(52)
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(14, 0, 14, 0)
        tb.setSpacing(8)

        self.toggle_sidebar_btn = QPushButton("☰")
        self.toggle_sidebar_btn.setObjectName("iconButton")
        self.toggle_sidebar_btn.setToolTip("Collapse / Expand Sidebar")
        self.toggle_sidebar_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_sidebar_btn.clicked.connect(self._toggle_sidebar)
        tb.addWidget(self.toggle_sidebar_btn)

        self.chat_title_label = QLabel("Command Center")
        self.chat_title_label.setObjectName("chatTitleLabel")
        tb.addWidget(self.chat_title_label)

        self.save_session_btn = QPushButton("☆ Save")
        self.save_session_btn.setObjectName("tinyActionBtn")
        self.save_session_btn.setCursor(Qt.PointingHandCursor)
        self.save_session_btn.clicked.connect(self._toggle_save_current_session)
        tb.addWidget(self.save_session_btn)

        tb.addStretch()

        # Unmistakable Microphone Status Indicator
        self.mic_status_pill = QLabel("● MIC OFF")
        self.mic_status_pill.setFixedHeight(28)
        self.mic_status_pill.setStyleSheet(
            "background:rgba(100,116,139,0.16);color:#94A3B8;border:1px solid #334155;"
            "border-radius:10px;padding:2px 10px;font-size:11px;font-weight:700;"
        )
        tb.addWidget(self.mic_status_pill, alignment=Qt.AlignVCenter)

        self.permission_pill = QLabel("🛡 3-TIER SECURITY")
        self.permission_pill.setObjectName("securityPill")
        self.permission_pill.setFixedHeight(28)
        tb.addWidget(self.permission_pill, alignment=Qt.AlignVCenter)

        self.clear_chat_top_btn = QPushButton("Clear")
        self.clear_chat_top_btn.setObjectName("ghostButton")
        self.clear_chat_top_btn.setCursor(Qt.PointingHandCursor)
        self.clear_chat_top_btn.clicked.connect(self._confirm_clear_current_chat)
        tb.addWidget(self.clear_chat_top_btn)

        self.toggle_right_btn = QPushButton("▤")
        self.toggle_right_btn.setObjectName("iconButton")
        self.toggle_right_btn.setToolTip("Collapse / Expand Telemetry Panel")
        self.toggle_right_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_right_btn.clicked.connect(self._toggle_right_panel)
        tb.addWidget(self.toggle_right_btn)
        layout.addWidget(top_bar)

        # Banners (Offline AI + Toast)
        self.offline_banner = QFrame()
        self.offline_banner.setObjectName("offlineBanner")
        self.offline_banner.setVisible(False)
        ob = QHBoxLayout(self.offline_banner)
        ob.setContentsMargins(12, 8, 12, 8)
        self.offline_msg_label = QLabel("Ollama AI is offline. Direct macOS commands still work locally.")
        self.offline_msg_label.setWordWrap(True)
        self.offline_msg_label.setStyleSheet("color:#FCA5A5;font-size:12px;")
        ob.addWidget(self.offline_msg_label, 1)
        retry_banner_btn = QPushButton("Retry Connection")
        retry_banner_btn.setObjectName("dangerButton")
        retry_banner_btn.clicked.connect(self._retry_ollama_connection)
        ob.addWidget(retry_banner_btn)

        banner_wrap = QWidget()
        bw_l = QVBoxLayout(banner_wrap)
        bw_l.setContentsMargins(16, 6, 16, 0)
        bw_l.setSpacing(4)
        bw_l.addWidget(self.offline_banner)
        self.toast = ToastBanner()
        bw_l.addWidget(self.toast)
        layout.addWidget(banner_wrap)

        # Main Stacked Workspace (7 Dedicated Panels)
        self.workspace_stack = QStackedWidget()

        # Page 0: Iron Man Command Center (DEFAULT)
        self.command_center = CommandCenterView()
        self.command_center.reactor_clicked.connect(self._on_reactor_clicked)
        self.command_center.command_triggered.connect(self._send_user_message)
        self.command_center.open_chat_view_requested.connect(self._show_chat_screen)
        self.workspace_stack.addWidget(self.command_center)

        # Page 1: Full Chat Transcript View (preserves Markdown, Code Copy, WelcomeScreen)
        chat_page = QWidget()
        chat_page.setObjectName("chatCanvas")
        cp_l = QVBoxLayout(chat_page)
        cp_l.setContentsMargins(0, 0, 0, 0)
        cp_l.setSpacing(0)

        self.chat_view_stack = QStackedWidget()
        self.welcome_screen = WelcomeScreen()
        self.welcome_screen.prompt_selected.connect(self._send_user_message)
        self.chat_view_stack.addWidget(self.welcome_screen)

        self.chat_scroll = QScrollArea()
        self.chat_scroll.setObjectName("chatScroll")
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setFrameShape(QFrame.NoFrame)
        self.messages_container = QWidget()
        self.messages_container.setObjectName("chatMessagesContainer")
        self.messages_layout = QVBoxLayout(self.messages_container)
        self.messages_layout.setContentsMargins(8, 12, 8, 12)
        self.messages_layout.setSpacing(4)
        self.messages_layout.addStretch(1)
        self.chat_scroll.setWidget(self.messages_container)
        self.chat_view_stack.addWidget(self.chat_scroll)

        cp_l.addWidget(self.chat_view_stack, 1)
        self.workspace_stack.addWidget(chat_page)

        # Page 2: System Control
        self.system_control = SystemControlPanel()
        self.system_control.command_requested.connect(self._execute_panel_command)
        self.workspace_stack.addWidget(self.system_control)

        # Page 3: File Assistant
        self.file_assistant = FileAssistantPanel()
        self.file_assistant.command_requested.connect(self._execute_panel_command)
        self.file_assistant.summarize_file_requested.connect(
            lambda p: self._send_user_message(f"Summarize file {p}")
        )
        self.workspace_stack.addWidget(self.file_assistant)

        # Page 4: Browser Assistant
        self.browser_assistant = BrowserAssistantPanel()
        self.browser_assistant.command_requested.connect(self._execute_panel_command)
        self.browser_assistant.run_prompt_requested.connect(self._send_user_message)
        self.workspace_stack.addWidget(self.browser_assistant)

        # Page 5: Personal Assistant
        self.personal_assistant = PersonalAssistantPanel()
        self.personal_assistant.command_requested.connect(self._execute_panel_command)
        self.workspace_stack.addWidget(self.personal_assistant)

        # Page 6: Settings & Security
        self.settings_screen = SettingsScreen()
        self.settings_screen.back_requested.connect(lambda: self._switch_page(self.PAGE_COMMAND_CENTER))
        self.settings_screen.settings_saved.connect(self._on_settings_saved)
        self.settings_screen.retry_ollama_requested.connect(self._retry_ollama_connection)
        self.settings_screen.test_mic_requested.connect(self._on_test_microphone)
        self.settings_screen.test_tts_requested.connect(self._on_test_tts)
        self.settings_screen.stop_tts_requested.connect(self._stop_speaking)
        self.settings_screen.appearance_changed.connect(self._on_live_appearance_change)
        self.workspace_stack.addWidget(self.settings_screen)

        layout.addWidget(self.workspace_stack, 1)

        # Thinking Indicator Strip
        self.thinking_bar = QLabel("  ●  JARVIS is executing your request…")
        self.thinking_bar.setStyleSheet("color:#38BDF8;font-size:12px;font-weight:600;padding:3px 20px;")
        self.thinking_bar.setVisible(False)
        layout.addWidget(self.thinking_bar)

        # Persistent Bottom Voice-First Control Bar + Text Fallback
        bottom_wrap = QWidget()
        bottom_layout = QVBoxLayout(bottom_wrap)
        bottom_layout.setContentsMargins(16, 4, 16, 12)
        bottom_layout.setSpacing(8)

        self.voice_dock = VoiceDockWidget()
        self.voice_dock.mic_toggled.connect(self._toggle_voice_capture)
        self.voice_dock.stop_tts_requested.connect(self._stop_speaking)
        bottom_layout.addWidget(self.voice_dock)

        composer = QFrame()
        composer.setObjectName("composerFrame")
        cl = QHBoxLayout(composer)
        cl.setContentsMargins(10, 6, 10, 6)
        cl.setSpacing(8)

        # Wake-Word Continuous Mode Toggle Button ("Hey JARVIS")
        self.wake_toggle_btn = QPushButton('👂 "Hey JARVIS": OFF')
        self.wake_toggle_btn.setCheckable(True)
        self.wake_toggle_btn.setFixedHeight(38)
        self.wake_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.wake_toggle_btn.setToolTip('Enable/disable hands-free "Hey JARVIS" wake word listening')
        self.wake_toggle_btn.clicked.connect(self._on_wake_toggle_clicked)
        cl.addWidget(self.wake_toggle_btn, alignment=Qt.AlignBottom)

        self.chat_input = ChatTextEdit()
        self.chat_input.setPlaceholderText(
            'Speak "Hey JARVIS…" or type a command (e.g., "Open Safari", "Prepare my workspace for coding")…'
        )
        self.chat_input.submit_requested.connect(self._on_send_clicked)
        cl.addWidget(self.chat_input, 1)

        self.quick_mic_btn = QPushButton("🎙")
        self.quick_mic_btn.setObjectName("iconButton")
        self.quick_mic_btn.setFixedSize(38, 38)
        self.quick_mic_btn.setToolTip("Push-to-Talk (Ctrl+L)")
        self.quick_mic_btn.setCursor(Qt.PointingHandCursor)
        self.quick_mic_btn.clicked.connect(self._toggle_voice_capture)
        cl.addWidget(self.quick_mic_btn, alignment=Qt.AlignBottom)

        self.stop_audio_btn = QPushButton("⏹ Stop")
        self.stop_audio_btn.setObjectName("dangerButton")
        self.stop_audio_btn.setFixedHeight(38)
        self.stop_audio_btn.setToolTip("Interrupt JARVIS speaking (Esc)")
        self.stop_audio_btn.setVisible(False)
        self.stop_audio_btn.clicked.connect(self._stop_speaking)
        cl.addWidget(self.stop_audio_btn, alignment=Qt.AlignBottom)

        self.send_btn = QPushButton("Execute")
        self.send_btn.setObjectName("primaryButton")
        self.send_btn.setFixedHeight(38)
        self.send_btn.setMinimumWidth(80)
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.clicked.connect(self._on_send_clicked)
        cl.addWidget(self.send_btn, alignment=Qt.AlignBottom)

        bottom_layout.addWidget(composer)
        layout.addWidget(bottom_wrap)
        return center

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+L"), self).activated.connect(self._toggle_voice_capture)
        QShortcut(QKeySequence(Qt.Key_Escape), self).activated.connect(self._on_escape_pressed)
        QShortcut(QKeySequence("Ctrl+N"), self).activated.connect(self._start_new_chat)
        QShortcut(QKeySequence("Ctrl+,"), self).activated.connect(self._show_settings_screen)

    def _apply_theme(self) -> None:
        qss = build_stylesheet(
            accent_key=self.settings.ui_accent_color,
            font_scale=self.settings.ui_font_scale,
            compact=self.settings.ui_compact_mode,
        )
        self.setStyleSheet(qss)
        self.command_center.set_animations_enabled(self.settings.ui_animations_enabled)
        self.welcome_screen.set_animations_enabled(self.settings.ui_animations_enabled)
        self.voice_dock.waveform.set_animations_enabled(self.settings.ui_animations_enabled)

    # ------------------------------------------------------------------
    # Startup & Background Telemetry
    # ------------------------------------------------------------------
    def _initialize_backend(self) -> None:
        if self._closing:
            return
        self.right_panel.update_service_status(model_name=self.settings.ollama_model, backend_text="Initializing…")
        self._refresh_voice_device_ui()

        async def _init_all():
            await self.conv_manager.initialize()
            await self.assistant._register_automation_handlers()
            ollama_status = await self.assistant.brain.check_connection()
            sessions = await self.conv_manager.list_sessions()
            reminders = await self.assistant.personal.db.get_reminders(include_completed=False)
            notes_res = await self.assistant.personal.list_notes()
            apps_res = await self.assistant.mac_controls.get_running_apps()
            return {
                "ollama": ollama_status,
                "sessions": sessions,
                "reminders": reminders,
                "notes": (notes_res.data or {}).get("notes", []) if notes_res.success else [],
                "apps": (apps_res.data or {}).get("apps", []) if apps_res.success else [],
            }

        self._init_future = self.bridge.submit(
            _init_all(), on_done=self._on_backend_initialized, on_error=self._on_backend_init_error
        )

    def _on_backend_initialized(self, data: dict) -> None:
        if self._closing:
            return
        self._apply_ollama_status(data.get("ollama", {}), notify=True)
        sessions = data.get("sessions", [])
        self._populate_session_list(sessions)

        reminders = data.get("reminders", [])
        notes = data.get("notes", [])
        self.personal_assistant.update_reminders(reminders)
        self.personal_assistant.update_notes(notes)
        self.right_panel.update_reminders_count(len(reminders))
        self.right_panel.update_active_apps(data.get("apps", []))

        # Initialize Whisper + local openWakeWord in background
        self.bridge.submit(
            self.voice_listener.initialize(),
            on_done=self._on_voice_ready,
            on_error=self._on_voice_init_error,
        )

        # Spoken Iron Man boot greeting on live desktop (skipped during offscreen automated tests)
        if not self._greeted and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            self._greeted = True
            if self.settings.tts_enabled:
                self._speak_text(self.command_center._time_greeting())

    def _on_backend_init_error(self, exc: Exception) -> None:
        logger.error(f"Startup initialization error: {exc}")
        self.toast.show_toast(f"Initialization notice: {exc}", "warning", 5000)
        self.right_panel.update_service_status(ollama_connected=False, backend_text="Degraded")

    def _on_voice_ready(self, ok: bool) -> None:
        self._refresh_voice_device_ui()
        if not ok and self.voice_listener.last_error:
            self.voice_dock.set_voice_error(
                f"Voice STT unavailable ({self.voice_listener.last_error}). Text & tools remain operational."
            )
        elif self.settings.wake_word_enabled and self.voice_listener.wake_word_detector.is_initialized():
            self._set_wake_word_mode(True)

    def _on_voice_init_error(self, exc: Exception) -> None:
        logger.warning(f"Voice init error: {exc}")
        self.voice_dock.set_voice_error(f"Voice initialization failed: {exc}. Text input remains active.")

    def _refresh_active_apps(self) -> None:
        if self._closing or not self.right_panel.isVisible() or not self.assistant._handlers_registered:
            return
        self.bridge.submit(
            self.assistant.mac_controls.get_running_apps(),
            on_done=lambda res: self.right_panel.update_active_apps((res.data or {}).get("apps", []))
            if res and res.success
            else None,
        )

    def _refresh_personal_data(self) -> None:
        if self._closing or not hasattr(self.assistant, "personal"):
            return

        async def _load():
            rems = await self.assistant.personal.db.get_reminders(include_completed=False)
            notes_res = await self.assistant.personal.list_notes()
            return rems, (notes_res.data or {}).get("notes", []) if notes_res.success else []

        def _done(res):
            rems, notes = res
            self.personal_assistant.update_reminders(rems)
            self.personal_assistant.update_notes(notes)
            self.right_panel.update_reminders_count(len(rems))

        self.bridge.submit(_load(), on_done=_done)

    def _apply_ollama_status(self, status: dict, notify: bool = False) -> None:
        connected = bool(status.get("connected"))
        model_ok = bool(status.get("model_available"))
        model = status.get("model", self.settings.ollama_model)
        self._ollama_online = connected and model_ok

        if self._ollama_online:
            self.sidebar_status_pill.setText("● ONLINE")
            self.sidebar_status_pill.setObjectName("statusPillOnline")
            self.offline_banner.setVisible(False)
            self.right_panel.update_service_status(ollama_connected=True, model_name=model, backend_text="Operational")
            if notify:
                self.toast.show_toast(f"All systems operational · {model} ready", "success")
        else:
            self.sidebar_status_pill.setText("● OFFLINE")
            self.sidebar_status_pill.setObjectName("statusPillOffline")
            err = status.get("error") or f"Ollama unavailable at {self.settings.ollama_host}."
            self.offline_msg_label.setText(err)
            self.offline_banner.setVisible(True)
            self.right_panel.update_service_status(ollama_connected=connected, model_name=model, backend_text="AI Offline")
            if notify:
                self.toast.show_toast("Ollama offline — direct macOS tools remain active", "warning", 5000)

        self._repolish(self.sidebar_status_pill)
        self.settings_screen.update_ollama_status(status)

    def _retry_ollama_connection(self) -> None:
        self.toast.show_toast("Reconnecting to Ollama…", "info", 2000)
        self.assistant.brain.set_model(self.settings.ollama_model)
        self.bridge.submit(
            self.assistant.brain.check_connection(),
            on_done=lambda status: self._apply_ollama_status(status, notify=True),
            on_error=lambda err: self.toast.show_toast(f"Connection failed: {err}", "error"),
        )

    def _refresh_voice_device_ui(self) -> None:
        dev = self.audio_manager.get_device_info()
        if dev["available"]:
            self.voice_dock.set_device_info(f"Mic: {dev['name']} · 16 kHz")
        else:
            self.voice_dock.set_device_info("Mic: Unavailable")

        tts_info = self.tts.get_status()
        mic_state = "RECORDING" if self._is_listening else ("WAKE ARMED" if self._wake_mode_active else "OFF")
        self.right_panel.update_service_status(
            mic_text=mic_state,
            tts_text=tts_info["active_engine"],
            tts_enabled=tts_info["enabled"],
        )
        self._update_mic_pill()

    def _update_mic_pill(self) -> None:
        if self._is_listening:
            self.mic_status_pill.setText("● MIC RECORDING")
            self.mic_status_pill.setStyleSheet(
                "background:rgba(239,68,68,0.22);color:#FCA5A5;border:1px solid #EF4444;"
                "border-radius:10px;padding:2px 10px;font-size:11px;font-weight:700;"
            )
        elif self._wake_mode_active:
            self.mic_status_pill.setText('● WAKE ARMED: "Hey JARVIS"')
            self.mic_status_pill.setStyleSheet(
                "background:rgba(6,182,212,0.18);color:#22D3EE;border:1px solid #06B6D4;"
                "border-radius:10px;padding:2px 10px;font-size:11px;font-weight:700;"
            )
        else:
            self.mic_status_pill.setText("● MIC OFF")
            self.mic_status_pill.setStyleSheet(
                "background:rgba(100,116,139,0.16);color:#94A3B8;border:1px solid #334155;"
                "border-radius:10px;padding:2px 10px;font-size:11px;font-weight:700;"
            )

    # ------------------------------------------------------------------
    # Navigation & Panel Controls
    # ------------------------------------------------------------------
    def _switch_page(self, page_idx: int) -> None:
        self.workspace_stack.setCurrentIndex(page_idx)
        for idx, btn in self._nav_buttons.items():
            btn.setProperty("active", "true" if idx == page_idx else "false")
            self._repolish(btn)

        titles = {
            self.PAGE_COMMAND_CENTER: "Command Center",
            self.PAGE_CHAT: "Chat Transcript",
            self.PAGE_SYSTEM_CONTROL: "System Control",
            self.PAGE_FILE_ASSISTANT: "File Assistant",
            self.PAGE_BROWSER_ASSISTANT: "Browser Assistant",
            self.PAGE_PERSONAL_ASSISTANT: "Personal Assistant",
            self.PAGE_SETTINGS: "Settings & Security",
        }
        if page_idx != self.PAGE_CHAT:
            self.chat_title_label.setText(titles.get(page_idx, "JARVIS"))
        if page_idx == self.PAGE_SETTINGS:
            self.settings_screen.refresh_dynamic_status()
        elif page_idx == self.PAGE_PERSONAL_ASSISTANT:
            self._refresh_personal_data()

    def _toggle_sidebar(self) -> None:
        self.left_sidebar.setVisible(not self.left_sidebar.isVisible())

    def _toggle_right_panel(self) -> None:
        visible = not self.right_panel.isVisible()
        self.right_panel.setVisible(visible)
        if visible:
            self.right_panel.refresh_system_metrics()

    def _show_chat_screen(self) -> None:
        self._switch_page(self.PAGE_CHAT)

    def _show_tools_screen(self) -> None:
        self._switch_page(self.PAGE_SYSTEM_CONTROL)

    def _show_settings_screen(self) -> None:
        self._switch_page(self.PAGE_SETTINGS)

    @staticmethod
    def _repolish(*widgets) -> None:
        for w in widgets:
            w.style().unpolish(w)
            w.style().polish(w)

    # ------------------------------------------------------------------
    # Conversation History & Persistence (SQLite)
    # ------------------------------------------------------------------
    def _set_history_filter(self, saved_only: bool) -> None:
        self._saved_filter_only = saved_only
        self.all_hist_btn.setProperty("active", "false" if saved_only else "true")
        self.saved_hist_btn.setProperty("active", "true" if saved_only else "false")
        self._repolish(self.all_hist_btn, self.saved_hist_btn)
        self._refresh_session_list()

    def _refresh_session_list(self) -> None:
        query = self.search_input.text().strip()
        self.bridge.submit(
            self.conv_manager.list_sessions(search_query=query, saved_only=self._saved_filter_only),
            on_done=self._populate_session_list,
        )

    def _populate_session_list(self, sessions: list[ConversationSession]) -> None:
        self._sessions_cache = sessions
        self.history_list.clear()
        active_sid = self.conv_manager.current_session_id
        for sess in sessions:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, sess.session_id)
            row = SessionRowWidget(sess, is_active=(sess.session_id == active_sid))
            row.toggle_saved.connect(self._on_toggle_session_saved)
            row.delete_requested.connect(self._on_delete_session_requested)
            item.setSizeHint(row.sizeHint())
            self.history_list.addItem(item)
            self.history_list.setItemWidget(item, row)
            if sess.session_id == active_sid:
                item.setSelected(True)
                self._current_session_saved = sess.saved
                self._update_save_button_ui()

    def _refresh_recent_commands(self) -> None:
        self.recent_cmds_list.clear()
        for cmd in self.assistant.recent_commands[:6]:
            self.recent_cmds_list.addItem(f"› {cmd}")

    def _on_history_item_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.UserRole)
        if sid:
            self._switch_page(self.PAGE_CHAT)
            self._load_session(sid)

    def _load_session(self, session_id: str) -> None:
        self.conv_manager.set_current_session(session_id)
        self.bridge.submit(
            self.conv_manager.get_session_messages(session_id),
            on_done=lambda entries: self._render_loaded_session(session_id, entries),
        )

    def _render_loaded_session(self, session_id: str, entries: list) -> None:
        self._clear_message_widgets()
        sess = next((s for s in self._sessions_cache if s.session_id == session_id), None)
        self.chat_title_label.setText(sess.title if sess else "Conversation")
        self._current_session_saved = bool(sess.saved) if sess else False
        self._update_save_button_ui()

        brain_msgs: list[ChatMessage] = []
        last_user = ""
        for entry in entries:
            if entry.role == "user":
                last_user = entry.content
            self._append_message_bubble(
                role=entry.role,
                content=entry.content,
                timestamp=entry.timestamp,
                prompt_for_retry=last_user if entry.role == "assistant" else "",
            )
            if entry.role in ("user", "assistant"):
                brain_msgs.append(ChatMessage(role=entry.role, content=entry.content))

        self.assistant.brain.set_conversation_history(brain_msgs)
        self.chat_view_stack.setCurrentIndex(1 if entries else 0)
        self._scroll_to_latest()
        self._refresh_session_list()

    def _start_new_chat(self) -> None:
        self.conv_manager.start_new_session()
        self.assistant.clear_conversation()
        self._clear_message_widgets()
        self._current_session_saved = False
        self._update_save_button_ui()
        self.chat_view_stack.setCurrentIndex(0)
        self.chat_input.setFocus()
        self._refresh_session_list()

    def _toggle_save_current_session(self) -> None:
        self._on_toggle_session_saved(self.conv_manager.current_session_id, not self._current_session_saved)

    def _on_toggle_session_saved(self, session_id: str, saved: bool) -> None:
        if session_id == self.conv_manager.current_session_id:
            self._current_session_saved = saved
            self._update_save_button_ui()
        self.bridge.submit(
            self.conv_manager.set_session_saved(session_id, saved),
            on_done=lambda _ok: (
                self._refresh_session_list(),
                self.toast.show_toast("Conversation saved" if saved else "Removed from Saved", "info", 2000),
            ),
        )

    def _update_save_button_ui(self) -> None:
        self.save_session_btn.setText("★ Saved" if self._current_session_saved else "☆ Save")

    def _on_delete_session_requested(self, session_id: str, title: str) -> None:
        reply = QMessageBox.question(
            self,
            "Delete Conversation",
            f'Delete "{title}" from local history?',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        was_active = session_id == self.conv_manager.current_session_id
        self.bridge.submit(
            self.conv_manager.delete_session(session_id),
            on_done=lambda _n: (
                self._start_new_chat() if was_active else self._refresh_session_list(),
                self.toast.show_toast("Conversation deleted", "info", 2200),
            ),
        )

    def _confirm_clear_current_chat(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear Conversation",
            "Clear all messages from the current conversation?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        sid = self.conv_manager.current_session_id
        self.bridge.submit(
            self.conv_manager.delete_session(sid),
            on_done=lambda _n: (
                self._start_new_chat(),
                self.toast.show_toast("Conversation cleared", "info", 2200),
            ),
        )

    # ------------------------------------------------------------------
    # Action Execution, Streaming & Spoken Response
    # ------------------------------------------------------------------
    def _clear_message_widgets(self) -> None:
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _append_message_bubble(
        self,
        role: str,
        content: str,
        timestamp: Optional[str] = None,
        prompt_for_retry: str = "",
        permission_level: Optional[str] = None,
        streaming: bool = False,
    ) -> MessageBubble:
        bubble = MessageBubble(
            role=role,
            content=content,
            timestamp=timestamp,
            prompt_for_retry=prompt_for_retry,
            permission_level=permission_level,
            streaming=streaming,
        )
        bubble.copy_requested.connect(lambda _t: self.toast.show_toast("Copied to clipboard", "info", 1800))
        bubble.speak_requested.connect(lambda text: self._speak_text(text, force=True))
        bubble.retry_requested.connect(self._send_user_message)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, bubble)
        self.chat_view_stack.setCurrentIndex(1)
        self._scroll_to_latest()
        return bubble

    def _scroll_to_latest(self) -> None:
        QTimer.singleShot(
            20,
            lambda: self.chat_scroll.verticalScrollBar().setValue(
                self.chat_scroll.verticalScrollBar().maximum()
            ),
        )

    def _on_send_clicked(self) -> None:
        text = self.chat_input.toPlainText().strip()
        if not text:
            return
        self.chat_input.clear()
        self._send_user_message(text)

    def _send_user_message(self, text: str) -> None:
        if not text or self._is_generating:
            return

        if self._is_speaking:
            self._stop_speaking()

        self._is_generating = True
        self.send_btn.setEnabled(False)
        self.thinking_bar.setText(f'  ●  Processing "{text[:60]}"…')
        self.thinking_bar.setVisible(True)
        self.command_center.set_state(ReactorState.THINKING)
        self.command_center.set_exchange(text, "Analyzing and planning your request…")
        self.voice_dock.set_state("RESPONDING")
        self.right_panel.update_service_status(backend_text="Executing…")
        self.right_panel.clear_action_plan()

        self._append_message_bubble("user", text)
        self._current_streaming_bubble = self._append_message_bubble(
            "assistant", "Thinking…", prompt_for_retry=text, streaming=True
        )

        sid = self.conv_manager.current_session_id

        def _on_token(token: str) -> None:
            self.bridge.call_on_ui(self._append_stream_token_ui, token)

        def _on_step(step: ActionStep) -> None:
            self.bridge.call_on_ui(self._on_plan_step_ui, step)

        async def _run():
            await self.conv_manager.add_message("user", text, session_id=sid)
            response = await self.assistant.process_text_stream(
                text, on_token=_on_token, on_step_update=_on_step
            )
            await self.conv_manager.add_message(
                "assistant",
                response.text,
                metadata={"command_executed": response.command_executed},
                session_id=sid,
            )
            return text, response

        self.bridge.submit(_run(), on_done=self._on_chat_response, on_error=self._on_chat_error)

    def _append_stream_token_ui(self, token: str) -> None:
        if self._current_streaming_bubble is not None:
            self._current_streaming_bubble.append_token(token)
            self._scroll_to_latest()

    def _on_plan_step_ui(self, step: ActionStep) -> None:
        self.command_center.set_state(ReactorState.EXECUTING, f"●  EXECUTING STEP {step.step_id}: {step.title.upper()}")
        self.right_panel.update_action_step(step)

    def _on_chat_response(self, payload: tuple[str, AssistantResponse]) -> None:
        user_text, response = payload
        self._is_generating = False
        self.send_btn.setEnabled(True)
        self.thinking_bar.setVisible(False)
        self._refresh_recent_commands()

        perm_level = response.command_result.permission_level if response.command_result else None

        if self._current_streaming_bubble is not None:
            self._current_streaming_bubble.finalize_content(response.text, permission_level=perm_level)
            self._current_streaming_bubble = None
        else:
            self._append_message_bubble("assistant", response.text, permission_level=perm_level)

        self.command_center.set_exchange(user_text, response.text)
        if self.workspace_stack.currentIndex() == self.PAGE_BROWSER_ASSISTANT:
            self.browser_assistant.display_output(response.text)

        self._scroll_to_latest()
        self._refresh_session_list()
        self._refresh_personal_data()

        if response.ollama_offline:
            self._apply_ollama_status(
                {
                    "connected": False,
                    "model": self.settings.ollama_model,
                    "model_available": False,
                    "error": response.error or "Ollama server unavailable",
                },
                notify=False,
            )
            self.command_center.set_state(ReactorState.ERROR)
            self.voice_dock.set_state("ERROR")
            return

        self.right_panel.update_service_status(backend_text="Operational")

        cmd_res = response.command_result
        if cmd_res and isinstance(cmd_res.data, dict) and cmd_res.data.get("requires_confirmation"):
            self.toast.show_toast("Approval required before executing action", "warning", 4000)
            if self.settings.tts_enabled:
                self._speak_text("That operation requires your approval.")
            self._prompt_command_confirmation(cmd_res.data["command"], cmd_res.data.get("args", {}))
            self._set_idle_or_armed_visual()
            return

        if response.command_executed and cmd_res:
            self.toast.show_toast(
                cmd_res.message.splitlines()[0][:95],
                "success" if cmd_res.success else "warning",
                3600,
            )

        spoken = response.spoken_text or response.text
        if self.settings.tts_enabled and spoken:
            self._speak_text(spoken)
        else:
            self._set_idle_or_armed_visual()

    def _on_chat_error(self, exc: Exception) -> None:
        self._is_generating = False
        self.send_btn.setEnabled(True)
        self.thinking_bar.setVisible(False)
        if self._current_streaming_bubble is not None:
            self._current_streaming_bubble.finalize_content(f"Error: {exc}")
            self._current_streaming_bubble = None
        self.command_center.set_state(ReactorState.ERROR)
        self.voice_dock.set_state("ERROR")
        self.toast.show_toast(f"System error: {exc}", "error", 5000)

    # ------------------------------------------------------------------
    # Direct Dedicated Panel Commands (Routed Authoritatively)
    # ------------------------------------------------------------------
    def _execute_panel_command(self, command: str, args: dict) -> None:
        self.right_panel.clear_action_plan()
        step = ActionStep(1, f"{command}", command, args, status="running")
        self.right_panel.update_action_step(step)

        def _done(res: CommandResult) -> None:
            step.permission_level = res.permission_level
            step.result_message = res.message
            if isinstance(res.data, dict) and res.data.get("requires_confirmation"):
                step.status = "needs_confirmation"
                self.right_panel.update_action_step(step)
                self._prompt_command_confirmation(res.data["command"], res.data.get("args", {}))
                return

            step.status = "done" if res.success else ("blocked" if res.permission_level == "restricted" else "failed")
            self.right_panel.update_action_step(step)
            self.toast.show_toast(res.message.splitlines()[0][:95], "success" if res.success else "warning", 3500)

            # Update relevant panel displays
            if command in ("search_files", "list_directory") and isinstance(res.data, dict):
                items = res.data.get("files") if "files" in res.data else res.data.get("items", [])
                self.file_assistant.display_results(res.message, items or [])
            elif command == "read_file" and isinstance(res.data, dict):
                self.file_assistant.display_preview(res.data.get("content", res.message))
            elif command in ("add_reminder", "complete_reminder", "add_note", "delete_note"):
                self._refresh_personal_data()
            else:
                self.system_control.show_result(res.message)

            if self.settings.tts_enabled and res.success and command in (
                "open_app", "set_volume", "mute_audio", "take_screenshot", "add_reminder", "open_url"
            ):
                self._speak_text(res.message)

        self.bridge.submit(self.assistant.router.route(command, args), on_done=_done)

    # ------------------------------------------------------------------
    # Level 2 Confirmation Dialog
    # ------------------------------------------------------------------
    def _prompt_command_confirmation(self, command: str, args: dict) -> None:
        dialog = PermissionConfirmDialog(command, args, self)
        approved = dialog.exec() == PermissionConfirmDialog.Accepted

        async def _exec_confirmed():
            res = await self.assistant.process_command_with_confirmation(command, args, confirmed=approved)
            await self.conv_manager.add_message(
                "system", f"[{command}] {res.message}", session_id=self.conv_manager.current_session_id
            )
            return res

        self.bridge.submit(_exec_confirmed(), on_done=self._on_confirmed_command_done)

    def _on_confirmed_command_done(self, result: CommandResult) -> None:
        self._append_message_bubble("system", result.message, permission_level=result.permission_level)
        self.command_center.set_exchange("Confirmation", result.message)
        self.toast.show_toast(result.message, "success" if result.success else "warning", 3800)
        self.settings_screen.refresh_dynamic_status()
        if self.settings.tts_enabled and result.success:
            self._speak_text(result.message)

    # ------------------------------------------------------------------
    # Voice-First: Wake Word ('Hey JARVIS'), Push-to-Talk & Speech Interrupt
    # ------------------------------------------------------------------
    def _wire_voice_callbacks(self) -> None:
        self.audio_manager.set_level_callback(
            lambda lvl: self.bridge.call_on_ui(self._on_audio_level_ui, lvl)
        )
        self.voice_listener.set_state_callback(
            lambda st: self.bridge.call_on_ui(self._on_listener_state_ui, st)
        )
        self.voice_listener.set_wake_callback(
            lambda res: self.bridge.call_on_ui(self._on_wake_word_fired_ui, res)
        )
        self.voice_listener.set_command_callback(
            lambda cmd: self.bridge.call_on_ui(self._on_voice_command_ui, cmd)
        )
        self.voice_listener.set_error_callback(
            lambda msg: self.bridge.call_on_ui(self._on_voice_error_ui, msg)
        )

    def _on_audio_level_ui(self, level: float) -> None:
        self.voice_dock.set_audio_level(level)
        self.command_center.set_audio_level(level)

    def _on_reactor_clicked(self) -> None:
        """Clicking the central Arc Reactor either interrupts TTS or triggers voice listening."""
        if self._is_speaking:
            self._stop_speaking()
            return
        self._toggle_voice_capture()

    def _on_wake_toggle_clicked(self, checked: bool) -> None:
        self._set_wake_word_mode(checked)

    def _set_wake_word_mode(self, enabled: bool) -> None:
        if enabled:
            self._wake_mode_active = True
            self.wake_toggle_btn.setChecked(True)
            self.wake_toggle_btn.setText('👂 "Hey JARVIS": ON')
            self.wake_toggle_btn.setObjectName("primaryButton")
            self._repolish(self.wake_toggle_btn)
            self.command_center.set_state(ReactorState.ARMED)
            self._refresh_voice_device_ui()
            self.toast.show_toast('Hands-free "Hey JARVIS" wake word armed', "success", 3200)
            self.bridge.submit(
                self.voice_listener.start_wake_word_mode(),
                on_done=self._on_wake_start_done,
                on_error=self._on_voice_error_ui,
            )
        else:
            self._wake_mode_active = False
            self._is_listening = False
            self.wake_toggle_btn.setChecked(False)
            self.wake_toggle_btn.setText('👂 "Hey JARVIS": OFF')
            self.wake_toggle_btn.setObjectName("")
            self._repolish(self.wake_toggle_btn)
            self.command_center.set_state(ReactorState.STANDBY)
            self.voice_dock.set_state("IDLE")
            self._refresh_voice_device_ui()
            self.toast.show_toast("Wake-word listening disabled · Microphone closed", "info", 2800)
            self.bridge.submit(self.voice_listener.stop_wake_word_mode())

    def _on_wake_start_done(self, ok: bool) -> None:
        if not ok:
            err = self.voice_listener.last_error or self.audio_manager._last_error or "Could not start wake-word listener."
            self.voice_dock.set_voice_error(err)
            self.toast.show_toast(err, "error", 6000)
            self._set_wake_word_mode(False)

    def _on_wake_word_fired_ui(self, result: WakeWordResult) -> None:
        """Barge-in interrupt TTS and activate listening visuals when 'Hey JARVIS' is heard."""
        if self._is_speaking:
            self._stop_speaking()
        self._is_listening = True
        self.command_center.set_state(ReactorState.LISTENING, '●  "HEY JARVIS" DETECTED  ·  LISTENING…')
        self.voice_dock.set_state("LISTENING")
        self.toast.show_toast(f'"Hey JARVIS" activated ({result.confidence:.0%}) — listening…', "info", 2800)
        self._refresh_voice_device_ui()

    def _toggle_voice_capture(self) -> None:
        if self._is_generating:
            self.toast.show_toast("Processing current request…", "info", 1800)
            return
        if self._is_speaking:
            self._stop_speaking()

        self.voice_dock.setVisible(True)
        if not self._is_listening:
            self.voice_dock.clear_feedback()
            self._is_listening = True
            self.command_center.set_state(ReactorState.LISTENING)
            self.voice_dock.set_state("LISTENING")
            self._refresh_voice_device_ui()
            self.toast.show_toast("Listening… speak your command (Ctrl+L or click core when done)", "info", 3000)
            self.bridge.submit(
                self.voice_listener.start_listening(manual_mode=True),
                on_done=self._on_start_listening_done,
                on_error=self._on_voice_error_ui,
            )
        else:
            self._is_listening = False
            self.command_center.set_state(ReactorState.PROCESSING)
            self.voice_dock.set_state("PROCESSING")
            self._refresh_voice_device_ui()
            self.bridge.submit(
                self.voice_listener.stop_listening(transcribe_buffered=True),
                on_error=self._on_voice_error_ui,
            )

    def _on_start_listening_done(self, ok: bool) -> None:
        if not ok:
            self._is_listening = False
            self.command_center.set_state(ReactorState.ERROR)
            self.voice_dock.set_state("ERROR")
            self._refresh_voice_device_ui()

    def _on_listener_state_ui(self, state: ListenerState) -> None:
        if state == ListenerState.LISTENING:
            self._is_listening = True
            self.command_center.set_state(ReactorState.LISTENING)
            self.voice_dock.set_state("LISTENING")
        elif state == ListenerState.PROCESSING:
            self._is_listening = False
            self.command_center.set_state(ReactorState.PROCESSING)
            self.voice_dock.set_state("PROCESSING")
        elif state == ListenerState.WAITING_WAKE_WORD:
            self._is_listening = False
            if not self._is_generating and not self._is_speaking:
                self.command_center.set_state(ReactorState.ARMED)
                self.voice_dock.set_state("IDLE")
        elif state == ListenerState.ERROR:
            self._is_listening = False
            self.command_center.set_state(ReactorState.ERROR)
            self.voice_dock.set_state("ERROR")
        else:
            self._is_listening = False
            if not self._is_generating and not self._is_speaking:
                self._set_idle_or_armed_visual()
        self._refresh_voice_device_ui()

    def _on_voice_command_ui(self, command: VoiceCommand) -> None:
        self._is_listening = False
        self.voice_dock.set_recognized_text(command.text)
        self._refresh_voice_device_ui()
        self._send_user_message(command.text)

    def _on_voice_error_ui(self, message) -> None:
        self._is_listening = False
        msg = str(message)
        self.voice_dock.set_voice_error(msg)
        self._set_idle_or_armed_visual()
        self._refresh_voice_device_ui()
        self.toast.show_toast(f"Voice notice: {msg}", "warning", 3800)

    def _set_idle_or_armed_visual(self) -> None:
        if self._wake_mode_active:
            self.command_center.set_state(ReactorState.ARMED)
        else:
            self.command_center.set_state(ReactorState.STANDBY)
        self.voice_dock.set_state("IDLE")
        self.right_panel.update_service_status(backend_text="Operational")

    def _speak_text(self, text: str, force: bool = False) -> None:
        if not text.strip():
            return
        if not force and not self.settings.tts_enabled:
            return
        self._is_speaking = True
        self.command_center.set_state(ReactorState.SPEAKING)
        self.voice_dock.set_state("SPEAKING")
        self.stop_audio_btn.setVisible(True)
        self.right_panel.update_service_status(backend_text="Speaking…")

        self.bridge.submit(
            self.tts.speak(text, force=force),
            on_done=self._on_tts_finished,
            on_error=self._on_tts_error,
        )

    def _on_tts_finished(self, result) -> None:
        self._is_speaking = False
        self.stop_audio_btn.setVisible(False)
        if not self._is_listening and not self._is_generating:
            self._set_idle_or_armed_visual()

    def _on_tts_error(self, exc: Exception) -> None:
        self._is_speaking = False
        self.stop_audio_btn.setVisible(False)
        self._set_idle_or_armed_visual()
        self.toast.show_toast(f"TTS notice: {exc}", "warning", 3200)

    def _stop_speaking(self) -> None:
        self.tts.stop_speaking()
        self._is_speaking = False
        self.stop_audio_btn.setVisible(False)
        if not self._is_listening and not self._is_generating:
            self._set_idle_or_armed_visual()
        self.toast.show_toast("Speech interrupted", "info", 1800)

    def _on_escape_pressed(self) -> None:
        if self._is_speaking:
            self._stop_speaking()
        elif self._is_listening:
            self._is_listening = False
            self.bridge.submit(self.voice_listener.stop_listening(transcribe_buffered=False))
            self._set_idle_or_armed_visual()
            self.toast.show_toast("Voice capture cancelled", "info", 2000)

    # ------------------------------------------------------------------
    # Settings Hooks
    # ------------------------------------------------------------------
    def _on_quick_toggle_tts(self, enabled: bool) -> None:
        self.settings.tts_enabled = enabled
        if not enabled:
            self._stop_speaking()
        self._refresh_voice_device_ui()
        self.toast.show_toast(f"Voice output {'enabled' if enabled else 'muted'}", "info", 2000)

    def _on_live_appearance_change(self, accent: str, font_scale: float, compact: bool) -> None:
        self.setStyleSheet(build_stylesheet(accent_key=accent, font_scale=font_scale, compact=compact))

    def _on_settings_saved(self) -> None:
        self.setWindowTitle(f"{self.settings.app_name} — Command Center")
        self.assistant.brain.set_model(self.settings.ollama_model)
        self._apply_theme()
        self._refresh_voice_device_ui()
        self.toast.show_toast("Settings saved", "success", 2500)

    def _on_test_microphone(self) -> None:
        self.toast.show_toast("Recording 1.5s microphone test…", "info", 2000)
        self.bridge.submit(
            self.audio_manager.test_microphone(duration=1.5),
            on_done=self.settings_screen.update_mic_test_result,
            on_error=lambda e: self.settings_screen.update_mic_test_result({"success": False, "message": str(e)}),
        )

    def _on_test_tts(self) -> None:
        self._speak_text("Good evening. All systems are operational.", force=True)

    # ------------------------------------------------------------------
    # Clean Shutdown
    # ------------------------------------------------------------------
    def closeEvent(self, event) -> None:
        logger.info("Shutting down JARVIS V3...")
        self._closing = True
        if self._init_timer.isActive():
            self._init_timer.stop()
        if self._apps_timer.isActive():
            self._apps_timer.stop()
        self.right_panel.stop_polling()
        self.tts.stop_speaking()
        try:
            if self._init_future is not None and not self._init_future.done():
                try:
                    self._init_future.result(timeout=3.0)
                except Exception:
                    pass

            async def _cleanup():
                await self.voice_listener.shutdown()
                await self.conv_manager.db.close()

            self.bridge.run_sync(_cleanup(), timeout=5.0)
        except Exception as e:
            logger.debug(f"Shutdown cleanup note: {e}")
        finally:
            self.bridge.stop()
        logger.info("JARVIS V3 shutdown complete")
        event.accept()


def load_stylesheet() -> str:
    settings = get_settings()
    return build_stylesheet(
        accent_key=settings.ui_accent_color,
        font_scale=settings.ui_font_scale,
        compact=settings.ui_compact_mode,
    )


def run_dashboard() -> int:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setApplicationName("JARVIS AI")
    app.setStyle("Fusion")

    window = JarvisDashboard()
    window.show()
    window.raise_()
    window.activateWindow()
    return app.exec()
