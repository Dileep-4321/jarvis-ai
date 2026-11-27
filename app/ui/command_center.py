"""JARVIS V3 Dedicated Command Center, System Control, File, Browser, and Personal Assistant Panels"""
from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QFrame,
    QLabel,
    QPushButton,
    QLineEdit,
    QPlainTextEdit,
    QComboBox,
    QSlider,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QInputDialog,
)

from app.core.config import get_settings
from app.ui.reactor import ArcReactorHUD, ReactorState


def _make_dark_scroll(inner: QWidget, obj_name: str, bg: str = "#070B14") -> QScrollArea:
    inner.setObjectName(obj_name)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    vp_name = f"{obj_name}Viewport"
    scroll.viewport().setObjectName(vp_name)
    scroll.setStyleSheet(
        f"QScrollArea {{ background-color:{bg}; border:none; }} "
        f"QWidget#{obj_name} {{ background-color:{bg}; }} "
        f"QWidget#{vp_name} {{ background-color:{bg}; }}"
    )
    scroll.setWidget(inner)
    return scroll


# ==============================================================================
# 1. IRON MAN COMMAND CENTER (DEFAULT LANDING VIEW)
# ==============================================================================
class CommandCenterView(QWidget):
    """Voice-first holographic JARVIS Command Center with interactive Arc Reactor core."""

    reactor_clicked = Signal()
    command_triggered = Signal(str)
    open_chat_view_requested = Signal()

    TACTICAL_COMMANDS = [
        ("⚡ Prepare Coding Workspace", "Prepare my workspace for coding"),
        ("🧭 Open Safari", "Open Safari"),
        ("💻 Open VS Code", "Open Visual Studio Code"),
        ("🔋 Battery && Diagnostics", "Run system diagnostics"),
        ("🌐 Search && Summarize Web", "Search the web for Apple Silicon M3 features and summarize"),
        ("📋 Upcoming Reminders", "Show my reminders"),
    ]

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("chatCanvas")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 18, 28, 12)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignCenter)

        # Top holographic mode badge
        self.hud_state_pill = QLabel("●  STANDBY  ·  CLICK CORE OR SAY \"HEY JARVIS\"")
        self.hud_state_pill.setObjectName("securityPill")
        self.hud_state_pill.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.hud_state_pill, alignment=Qt.AlignCenter)

        # Central Interactive Arc Reactor Core
        self.reactor = ArcReactorHUD(diameter=242)
        self.reactor.clicked.connect(self.reactor_clicked.emit)
        layout.addWidget(self.reactor, alignment=Qt.AlignCenter)

        # Primary spoken readout headline
        self.greeting_label = QLabel(self._time_greeting())
        self.greeting_label.setObjectName("welcomeGreeting")
        self.greeting_label.setAlignment(Qt.AlignCenter)
        self.greeting_label.setWordWrap(True)
        layout.addWidget(self.greeting_label)

        # Concise live response / status caption card
        self.caption_card = QFrame()
        self.caption_card.setObjectName("glassCard")
        self.caption_card.setMaximumWidth(720)
        cc_l = QVBoxLayout(self.caption_card)
        cc_l.setContentsMargins(16, 12, 16, 12)
        cc_l.setSpacing(6)

        cap_hdr = QHBoxLayout()
        self.last_user_label = QLabel("Awaiting your command.")
        self.last_user_label.setStyleSheet("color:#38BDF8;font-size:12px;font-weight:600;")
        self.last_user_label.setWordWrap(True)
        cap_hdr.addWidget(self.last_user_label, 1)

        transcript_btn = QPushButton("Full Transcript →")
        transcript_btn.setObjectName("tinyActionBtn")
        transcript_btn.setCursor(Qt.PointingHandCursor)
        transcript_btn.clicked.connect(self.open_chat_view_requested.emit)
        cap_hdr.addWidget(transcript_btn)
        cc_l.addLayout(cap_hdr)

        self.jarvis_readout = QLabel(
            "All systems are operational. Speak a command, click the core, or choose a tactical action below."
        )
        self.jarvis_readout.setWordWrap(True)
        self.jarvis_readout.setStyleSheet("color:#E2E8F0;font-size:13px;line-height:1.45;")
        cc_l.addWidget(self.jarvis_readout)
        layout.addWidget(self.caption_card, alignment=Qt.AlignCenter)

        # Tactical One-Tap Action Grid
        grid_wrap = QWidget()
        grid_wrap.setMaximumWidth(720)
        grid = QGridLayout(grid_wrap)
        grid.setSpacing(8)
        grid.setContentsMargins(0, 4, 0, 0)
        for idx, (label, cmd) in enumerate(self.TACTICAL_COMMANDS):
            btn = QPushButton(label)
            btn.setObjectName("promptCard")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(42)
            btn.clicked.connect(lambda _=False, c=cmd: self.command_triggered.emit(c))
            grid.addWidget(btn, idx // 3, idx % 3)
        layout.addWidget(grid_wrap, alignment=Qt.AlignCenter)

        layout.addStretch(1)

    @staticmethod
    def _time_greeting() -> str:
        hour = datetime.now().hour
        if 5 <= hour < 12:
            return "Good morning. All systems are operational."
        elif 12 <= hour < 17:
            return "Good afternoon. All systems are operational."
        return "Good evening. All systems are operational."

    def set_state(self, state: str, detail: str = "") -> None:
        self.reactor.set_state(state)
        labels = {
            ReactorState.STANDBY: '●  STANDBY  ·  CLICK CORE OR PRESS CTRL+L',
            ReactorState.ARMED: '●  WAKE-WORD ARMED  ·  SAY "HEY JARVIS"',
            ReactorState.LISTENING: '●  LISTENING  ·  SPEAK YOUR COMMAND NOW',
            ReactorState.PROCESSING: '●  TRANSCRIBING SPEECH',
            ReactorState.THINKING: '●  ANALYZING & PLANNING',
            ReactorState.EXECUTING: '●  EXECUTING ACTION PLAN',
            ReactorState.SPEAKING: '●  SPEAKING  ·  CLICK CORE OR ESC TO INTERRUPT',
            ReactorState.ERROR: '●  SYSTEM NOTICE',
        }
        text = detail or labels.get(state.lower(), f"●  {state.upper()}")
        self.hud_state_pill.setText(text)

    def set_audio_level(self, level: float) -> None:
        self.reactor.set_audio_level(level)

    def set_exchange(self, user_text: str, jarvis_text: str) -> None:
        self.last_user_label.setText(f'Command: "{user_text}"')
        short = jarvis_text.strip()
        if len(short) > 420:
            short = short[:420] + "…  (open Full Transcript to read all)"
        self.jarvis_readout.setText(short)

    def set_animations_enabled(self, enabled: bool) -> None:
        self.reactor.set_animations_enabled(enabled)


# ==============================================================================
# 2. SYSTEM CONTROL PANEL (APPS, VOLUME, MEDIA, SCREENSHOT, DEV SERVERS)
# ==============================================================================
class SystemControlPanel(QWidget):
    """Real macOS System Control panel routed strictly through CommandRouter."""

    command_requested = Signal(str, dict)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.settings = get_settings()
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("System Control")
        title.setStyleSheet("font-size:20px;font-weight:700;color:#F8FAFC;")
        hdr.addWidget(title)
        hdr.addStretch()

        diag_btn = QPushButton("Run System Diagnostics")
        diag_btn.setObjectName("primaryButton")
        diag_btn.setCursor(Qt.PointingHandCursor)
        diag_btn.clicked.connect(lambda: self.command_requested.emit("get_system_info", {}))
        hdr.addWidget(diag_btn)
        root.addLayout(hdr)

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 6, 0)
        bl.setSpacing(14)

        # Audio & Media Controls
        media_card = QFrame()
        media_card.setObjectName("glassCard")
        ml = QVBoxLayout(media_card)
        ml.setContentsMargins(16, 14, 16, 14)
        ml.setSpacing(10)
        m_hdr = QLabel("AUDIO, MEDIA & CAPTURE CONTROLS  ·  LEVEL 1 SAFE")
        m_hdr.setObjectName("sectionHeader")
        ml.addWidget(m_hdr)

        vol_row = QHBoxLayout()
        vol_row.setSpacing(10)
        vol_lbl = QLabel("Output Volume:")
        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(50)
        self.vol_val_lbl = QLabel("50%")
        self.vol_val_lbl.setObjectName("monoText")
        self.vol_slider.valueChanged.connect(lambda v: self.vol_val_lbl.setText(f"{v}%"))
        apply_vol_btn = QPushButton("Set Volume")
        apply_vol_btn.setCursor(Qt.PointingHandCursor)
        apply_vol_btn.clicked.connect(
            lambda: self.command_requested.emit("set_volume", {"level": self.vol_slider.value()})
        )
        vol_row.addWidget(vol_lbl)
        vol_row.addWidget(self.vol_slider, 1)
        vol_row.addWidget(self.vol_val_lbl)
        vol_row.addWidget(apply_vol_btn)
        ml.addLayout(vol_row)

        ctl_grid = QGridLayout()
        ctl_grid.setSpacing(8)
        controls = [
            ("🔇 Mute", "mute_audio", {"muted": True}),
            ("🔊 Unmute", "mute_audio", {"muted": False}),
            ("⏯ Play / Pause", "play_pause_media", {}),
            ("⏭ Next Track", "next_track", {}),
            ("📸 Screenshot (Desktop)", "take_screenshot", {}),
            ("🌐 Network Status", "get_network_status", {}),
            ("🧪 Dev Servers", "check_dev_servers", {}),
        ]
        for idx, (label, cmd, args) in enumerate(controls):
            b = QPushButton(label)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=cmd, a=args: self.command_requested.emit(c, a))
            ctl_grid.addWidget(b, idx // 4, idx % 4)
        ml.addLayout(ctl_grid)
        bl.addWidget(media_card)

        # Approved macOS Applications
        app_card = QFrame()
        app_card.setObjectName("glassCard")
        al = QVBoxLayout(app_card)
        al.setContentsMargins(16, 14, 16, 14)
        al.setSpacing(10)
        a_hdr = QLabel("APPROVED MACOS APPLICATIONS  ·  OPEN/SWITCH (SAFE) · CLOSE (CONFIRM)")
        a_hdr.setObjectName("sectionHeader")
        al.addWidget(a_hdr)

        grid = QGridLayout()
        grid.setSpacing(8)
        for idx, app_name in enumerate(self.settings.allowed_apps_list):
            row_frame = QFrame()
            row_frame.setStyleSheet(
                "QFrame { background:#0B1222; border:1px solid #1C2A45; border-radius:10px; }"
            )
            rl = QHBoxLayout(row_frame)
            rl.setContentsMargins(12, 8, 10, 8)
            rl.setSpacing(6)
            nl = QLabel(app_name)
            nl.setStyleSheet("font-weight:600;color:#F1F5F9;border:none;background:transparent;")
            rl.addWidget(nl, 1)

            open_b = QPushButton("Open")
            open_b.setCursor(Qt.PointingHandCursor)
            open_b.clicked.connect(lambda _=False, a=app_name: self.command_requested.emit("open_app", {"app_name": a}))
            rl.addWidget(open_b)

            close_b = QPushButton("Close")
            close_b.setObjectName("ghostButton")
            close_b.setCursor(Qt.PointingHandCursor)
            close_b.clicked.connect(lambda _=False, a=app_name: self.command_requested.emit("close_app", {"app_name": a}))
            rl.addWidget(close_b)

            grid.addWidget(row_frame, idx // 2, idx % 2)
        al.addLayout(grid)
        bl.addWidget(app_card)

        self.status_output = QLabel("Ready to execute approved macOS system controls.")
        self.status_output.setWordWrap(True)
        self.status_output.setObjectName("mutedLabel")
        bl.addWidget(self.status_output)
        bl.addStretch()

        root.addWidget(_make_dark_scroll(body, "sysControlBody"), 1)

    def show_result(self, text: str) -> None:
        self.status_output.setText(text)


# ==============================================================================
# 3. FILE ASSISTANT PANEL
# ==============================================================================
class FileAssistantPanel(QWidget):
    """Approved-folder File Assistant with Search, Read, AI Summarize, Create File/Folder (CONFIRM)."""

    command_requested = Signal(str, dict)
    summarize_file_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.settings = get_settings()
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("File Assistant")
        title.setStyleSheet("font-size:20px;font-weight:700;color:#F8FAFC;")
        hdr.addWidget(title)
        hdr.addStretch()

        create_file_btn = QPushButton("+ Create File (Confirm)")
        create_file_btn.setCursor(Qt.PointingHandCursor)
        create_file_btn.clicked.connect(self._prompt_create_file)
        hdr.addWidget(create_file_btn)

        create_dir_btn = QPushButton("+ Create Folder (Confirm)")
        create_dir_btn.setCursor(Qt.PointingHandCursor)
        create_dir_btn.clicked.connect(self._prompt_create_folder)
        hdr.addWidget(create_dir_btn)
        root.addLayout(hdr)

        card = QFrame()
        card.setObjectName("glassCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        sec_note = QLabel("APPROVED FOLDERS ONLY  ·  NEXORA, JARVIS_Backup & JARVIS_AI_V2 HARD-BLOCKED")
        sec_note.setObjectName("sectionHeader")
        cl.addWidget(sec_note)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.dir_combo = QComboBox()
        self.dir_combo.addItem("All Approved Folders", "")
        for d in self.settings.allowed_directories_list:
            self.dir_combo.addItem(str(d), str(d))
        controls.addWidget(self.dir_combo)

        self.query_input = QLineEdit()
        self.query_input.setPlaceholderText("Search filename…")
        self.query_input.returnPressed.connect(self._on_search)
        controls.addWidget(self.query_input, 1)

        search_btn = QPushButton("Search")
        search_btn.setObjectName("primaryButton")
        search_btn.setCursor(Qt.PointingHandCursor)
        search_btn.clicked.connect(self._on_search)
        controls.addWidget(search_btn)

        list_btn = QPushButton("List Folder")
        list_btn.setCursor(Qt.PointingHandCursor)
        list_btn.clicked.connect(self._on_list)
        controls.addWidget(list_btn)
        cl.addLayout(controls)

        self.status_lbl = QLabel("Browse or search your approved directories.")
        self.status_lbl.setObjectName("mutedLabel")
        cl.addWidget(self.status_lbl)

        self.results_list = QListWidget()
        self.results_list.setObjectName("historyList")
        self.results_list.setMinimumHeight(210)
        cl.addWidget(self.results_list, 1)

        action_row = QHBoxLayout()
        read_btn = QPushButton("Read Selected File")
        read_btn.setCursor(Qt.PointingHandCursor)
        read_btn.clicked.connect(self._on_read_selected)
        action_row.addWidget(read_btn)

        sum_btn = QPushButton("Summarize Selected with AI")
        sum_btn.setObjectName("primaryButton")
        sum_btn.setCursor(Qt.PointingHandCursor)
        sum_btn.clicked.connect(self._on_summarize_selected)
        action_row.addWidget(sum_btn)

        open_finder_btn = QPushButton("Open Folder in Finder")
        open_finder_btn.setCursor(Qt.PointingHandCursor)
        open_finder_btn.clicked.connect(self._on_open_folder)
        action_row.addWidget(open_finder_btn)
        action_row.addStretch()
        cl.addLayout(action_row)

        self.preview_box = QPlainTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setObjectName("codeContent")
        self.preview_box.setPlaceholderText("File preview or AI summary will appear here…")
        self.preview_box.setMaximumHeight(160)
        cl.addWidget(self.preview_box)

        root.addWidget(card, 1)

    def _on_search(self) -> None:
        q = self.query_input.text().strip()
        d = self.dir_combo.currentData() or ""
        if not q:
            self._on_list()
            return
        args = {"query": q}
        if d:
            args["directory"] = d
        self.command_requested.emit("search_files", args)

    def _on_list(self) -> None:
        d = self.dir_combo.currentData() or ""
        args = {"path": d} if d else {}
        self.command_requested.emit("list_directory", args)

    def _selected_path(self) -> Optional[str]:
        item = self.results_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _on_read_selected(self) -> None:
        p = self._selected_path()
        if p:
            self.command_requested.emit("read_file", {"path": p})

    def _on_summarize_selected(self) -> None:
        p = self._selected_path()
        if p:
            self.summarize_file_requested.emit(p)

    def _on_open_folder(self) -> None:
        d = self.dir_combo.currentData() or str(self.settings.allowed_directories_list[0])
        self.command_requested.emit("open_folder", {"path": d})

    def _prompt_create_file(self) -> None:
        base = self.dir_combo.currentData() or "~/Documents"
        name, ok = QInputDialog.getText(self, "Create File (Requires Confirmation)", f"Filename inside {base}:")
        if not ok or not name.strip():
            return
        content, ok2 = QInputDialog.getMultiLineText(self, "File Content", "Initial text content:")
        if not ok2:
            return
        full_path = f"{base.rstrip('/')}/{name.strip()}"
        self.command_requested.emit("create_file", {"path": full_path, "content": content})

    def _prompt_create_folder(self) -> None:
        base = self.dir_combo.currentData() or "~/Documents"
        name, ok = QInputDialog.getText(self, "Create Folder (Requires Confirmation)", f"Folder name inside {base}:")
        if not ok or not name.strip():
            return
        full_path = f"{base.rstrip('/')}/{name.strip()}"
        self.command_requested.emit("create_folder", {"path": full_path})

    def display_results(self, message: str, items: list[dict]) -> None:
        self.status_lbl.setText(message)
        self.results_list.clear()
        for item in items:
            icon = "📁" if item.get("is_directory") else "📄"
            path = item.get("path") or ""
            lw = QListWidgetItem(f"  {icon}  {item.get('name', path)}   —   {path}")
            lw.setData(Qt.UserRole, path)
            self.results_list.addItem(lw)

    def display_preview(self, text: str) -> None:
        self.preview_box.setPlainText(text)


# ==============================================================================
# 4. BROWSER ASSISTANT PANEL
# ==============================================================================
class BrowserAssistantPanel(QWidget):
    """Safe read-only Browser Assistant: Web Search, Website Opener, and Page Summarization."""

    run_prompt_requested = Signal(str)
    command_requested = Signal(str, dict)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(12)

        title = QLabel("Browser Assistant")
        title.setStyleSheet("font-size:20px;font-weight:700;color:#F8FAFC;")
        root.addWidget(title)

        card = QFrame()
        card.setObjectName("glassCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        lbl = QLabel("WEB SEARCH, SUMMARIZATION & QUICK SITES  ·  READ-ONLY SAFE")
        lbl.setObjectName("sectionHeader")
        cl.addWidget(lbl)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Enter a search query or URL (e.g., Apple Silicon M3 specs or https://python.org)…")
        self.search_input.returnPressed.connect(self._on_search_summarize)
        search_row.addWidget(self.search_input, 1)

        sum_btn = QPushButton("Search && Summarize")
        sum_btn.setObjectName("primaryButton")
        sum_btn.setCursor(Qt.PointingHandCursor)
        sum_btn.clicked.connect(self._on_search_summarize)
        search_row.addWidget(sum_btn)

        open_btn = QPushButton("Open in Browser")
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.clicked.connect(self._on_open_url)
        search_row.addWidget(open_btn)
        cl.addLayout(search_row)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(8)
        for site in ("Google", "GitHub", "YouTube", "Wikipedia", "StackOverflow"):
            b = QPushButton(f"🌐 {site}")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, s=site.lower(): self.command_requested.emit("open_url", {"url": s}))
            quick_row.addWidget(b)
        quick_row.addStretch()
        cl.addLayout(quick_row)

        self.output_view = QPlainTextEdit()
        self.output_view.setReadOnly(True)
        self.output_view.setObjectName("codeContent")
        self.output_view.setPlaceholderText("Web search summaries and extracted information appear here…")
        cl.addWidget(self.output_view, 1)

        root.addWidget(card, 1)

    def _on_search_summarize(self) -> None:
        raw = self.search_input.text().strip()
        if not raw:
            return
        if raw.startswith(("http://", "https://")) or ("." in raw and " " not in raw):
            self.output_view.setPlainText(f"Fetching and summarizing {raw}…")
            self.run_prompt_requested.emit(f"Summarize page {raw}")
        else:
            self.output_view.setPlainText(f"Searching and summarizing '{raw}'…")
            self.run_prompt_requested.emit(f"Search the web for {raw} and summarize")

    def _on_open_url(self) -> None:
        raw = self.search_input.text().strip()
        if not raw:
            return
        self.command_requested.emit("open_url", {"url": raw})

    def display_output(self, text: str) -> None:
        self.output_view.setPlainText(text)


# ==============================================================================
# 5. PERSONAL ASSISTANT PANEL (REMINDERS, NOTES, DAILY TASKS)
# ==============================================================================
class PersonalAssistantPanel(QWidget):
    """SQLite-backed Reminders, Personal Notes, Daily Tasks, and macOS Notifications."""

    command_requested = Signal(str, dict)
    refresh_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Personal Assistant")
        title.setStyleSheet("font-size:20px;font-weight:700;color:#F8FAFC;")
        hdr.addWidget(title)
        hdr.addStretch()

        notif_btn = QPushButton("🔔 Test macOS Notification")
        notif_btn.setCursor(Qt.PointingHandCursor)
        notif_btn.clicked.connect(
            lambda: self.command_requested.emit(
                "send_notification",
                {"title": "JARVIS AI", "message": "All personal reminders and tasks are synced."},
            )
        )
        hdr.addWidget(notif_btn)
        root.addLayout(hdr)

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 6, 0)
        bl.setSpacing(14)

        # Reminders Card
        rem_card = QFrame()
        rem_card.setObjectName("glassCard")
        rl = QVBoxLayout(rem_card)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(10)
        rl.addWidget(self._hdr("REMINDERS & DAILY TASKS  ·  PERSISTED IN SQLITE"))

        add_rem_row = QHBoxLayout()
        self.rem_input = QLineEdit()
        self.rem_input.setPlaceholderText("New reminder or task…")
        self.rem_input.returnPressed.connect(self._on_add_reminder)
        self.rem_due = QLineEdit()
        self.rem_due.setPlaceholderText("Due (optional, e.g., 5:00 PM)")
        self.rem_due.setFixedWidth(180)
        add_rem_btn = QPushButton("Add Reminder")
        add_rem_btn.setObjectName("primaryButton")
        add_rem_btn.setCursor(Qt.PointingHandCursor)
        add_rem_btn.clicked.connect(self._on_add_reminder)
        add_rem_row.addWidget(self.rem_input, 1)
        add_rem_row.addWidget(self.rem_due)
        add_rem_row.addWidget(add_rem_btn)
        rl.addLayout(add_rem_row)

        self.reminders_list = QListWidget()
        self.reminders_list.setObjectName("historyList")
        self.reminders_list.setMinimumHeight(140)
        rl.addWidget(self.reminders_list)

        rem_actions = QHBoxLayout()
        done_btn = QPushButton("✓ Mark Selected Complete")
        done_btn.setCursor(Qt.PointingHandCursor)
        done_btn.clicked.connect(self._on_complete_selected)
        rem_actions.addWidget(done_btn)
        rem_actions.addStretch()
        rl.addLayout(rem_actions)
        bl.addWidget(rem_card)

        # Notes Card
        note_card = QFrame()
        note_card.setObjectName("glassCard")
        nl = QVBoxLayout(note_card)
        nl.setContentsMargins(16, 14, 16, 14)
        nl.setSpacing(10)
        nl.addWidget(self._hdr("PERSONAL NOTES"))

        note_row = QHBoxLayout()
        self.note_title = QLineEdit()
        self.note_title.setPlaceholderText("Note title…")
        self.note_title.setFixedWidth(190)
        self.note_body = QLineEdit()
        self.note_body.setPlaceholderText("Write a quick note…")
        self.note_body.returnPressed.connect(self._on_add_note)
        add_note_btn = QPushButton("Save Note")
        add_note_btn.setObjectName("primaryButton")
        add_note_btn.setCursor(Qt.PointingHandCursor)
        add_note_btn.clicked.connect(self._on_add_note)
        note_row.addWidget(self.note_title)
        note_row.addWidget(self.note_body, 1)
        note_row.addWidget(add_note_btn)
        nl.addLayout(note_row)

        self.notes_list = QListWidget()
        self.notes_list.setObjectName("historyList")
        self.notes_list.setMinimumHeight(130)
        nl.addWidget(self.notes_list)

        note_actions = QHBoxLayout()
        del_note_btn = QPushButton("Delete Selected Note")
        del_note_btn.setObjectName("dangerButton")
        del_note_btn.setCursor(Qt.PointingHandCursor)
        del_note_btn.clicked.connect(self._on_delete_selected_note)
        note_actions.addWidget(del_note_btn)
        note_actions.addStretch()
        nl.addLayout(note_actions)
        bl.addWidget(note_card)
        bl.addStretch()

        root.addWidget(_make_dark_scroll(body, "personalBody"), 1)

    @staticmethod
    def _hdr(text: str) -> QLabel:
        l = QLabel(text)
        l.setObjectName("sectionHeader")
        return l

    def _on_add_reminder(self) -> None:
        title = self.rem_input.text().strip()
        due = self.rem_due.text().strip() or None
        if not title:
            return
        self.rem_input.clear()
        self.rem_due.clear()
        self.command_requested.emit("add_reminder", {"title": title, "due_at": due})

    def _on_complete_selected(self) -> None:
        item = self.reminders_list.currentItem()
        if not item:
            return
        rid = item.data(Qt.UserRole)
        if rid is not None:
            self.command_requested.emit("complete_reminder", {"reminder_id": int(rid)})

    def _on_add_note(self) -> None:
        title = self.note_title.text().strip()
        content = self.note_body.text().strip()
        if not title and not content:
            return
        self.note_title.clear()
        self.note_body.clear()
        self.command_requested.emit("add_note", {"title": title or content[:40], "content": content or title})

    def _on_delete_selected_note(self) -> None:
        item = self.notes_list.currentItem()
        if not item:
            return
        nid = item.data(Qt.UserRole)
        if nid:
            self.command_requested.emit("delete_note", {"note_id": str(nid)})

    def update_reminders(self, reminders: list[dict]) -> None:
        self.reminders_list.clear()
        for r in reminders:
            due = f"  ·  Due: {r['due_at']}" if r.get("due_at") else ""
            lw = QListWidgetItem(f"  ○  {r['title']}{due}")
            lw.setData(Qt.UserRole, r["id"])
            self.reminders_list.addItem(lw)

    def update_notes(self, notes: list[dict]) -> None:
        self.notes_list.clear()
        for n in notes:
            lw = QListWidgetItem(f"  📝  {n['title']}  —  {n['content'][:90]}")
            lw.setData(Qt.UserRole, n["id"])
            self.notes_list.addItem(lw)
