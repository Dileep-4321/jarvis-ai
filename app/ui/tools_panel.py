"""JARVIS AI System Tools View - Approved App Launcher, Approved File Explorer, and System Snapshot"""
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
    QComboBox,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
)

from app.core.config import get_settings


class SystemToolsScreen(QWidget):
    """Interactive System Tools panel routed strictly through JARVIS's backend CommandRouter."""

    back_requested = Signal()
    launch_app_requested = Signal(str)
    close_app_requested = Signal(str)
    search_files_requested = Signal(str, str)  # query, directory
    list_directory_requested = Signal(str)
    run_system_report_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.settings = get_settings()
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        back_btn = QPushButton("← Back to Chat")
        back_btn.setObjectName("ghostButton")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.clicked.connect(self.back_requested.emit)
        header.addWidget(back_btn)

        title = QLabel("System Tools")
        title.setStyleSheet("font-size:20px;font-weight:700;color:#F8FAFC;")
        header.addWidget(title)
        header.addStretch()

        sys_btn = QPushButton("Send System Report to Chat")
        sys_btn.setObjectName("primaryButton")
        sys_btn.setCursor(Qt.PointingHandCursor)
        sys_btn.clicked.connect(self.run_system_report_requested.emit)
        header.addWidget(sys_btn)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background-color:#070B14; border:none; }")
        scroll.viewport().setObjectName("toolsViewport")
        scroll.viewport().setStyleSheet("QWidget#toolsViewport { background-color:#070B14; }")
        body = QWidget()
        body.setObjectName("chatCanvas")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 6, 0)
        body_layout.setSpacing(16)

        # Approved Applications Card
        app_card = QFrame()
        app_card.setObjectName("glassCard")
        app_layout = QVBoxLayout(app_card)
        app_layout.setContentsMargins(16, 14, 16, 14)
        app_layout.setSpacing(10)

        app_hdr = QHBoxLayout()
        hdr_lbl = QLabel("APPROVED APPLICATIONS  ·  LEVEL 1 SAFE (OPEN) / LEVEL 2 CONFIRM (CLOSE)")
        hdr_lbl.setObjectName("sectionHeader")
        app_hdr.addWidget(hdr_lbl)
        app_hdr.addStretch()
        app_layout.addLayout(app_hdr)

        grid = QGridLayout()
        grid.setSpacing(8)
        apps = self.settings.allowed_apps_list
        for idx, app_name in enumerate(apps):
            row_frame = QFrame()
            row_frame.setStyleSheet(
                "QFrame { background:#0B1222; border:1px solid #1C2A45; border-radius:10px; }"
            )
            rl = QHBoxLayout(row_frame)
            rl.setContentsMargins(12, 8, 10, 8)
            rl.setSpacing(8)

            name_lbl = QLabel(app_name)
            name_lbl.setStyleSheet("font-weight:600;color:#F1F5F9;border:none;background:transparent;")
            rl.addWidget(name_lbl, 1)

            open_btn = QPushButton("Open")
            open_btn.setCursor(Qt.PointingHandCursor)
            open_btn.clicked.connect(lambda _=False, a=app_name: self.launch_app_requested.emit(a))
            rl.addWidget(open_btn)

            close_btn = QPushButton("Close")
            close_btn.setObjectName("ghostButton")
            close_btn.setToolTip("Requires Level 2 confirmation")
            close_btn.setCursor(Qt.PointingHandCursor)
            close_btn.clicked.connect(lambda _=False, a=app_name: self.close_app_requested.emit(a))
            rl.addWidget(close_btn)

            grid.addWidget(row_frame, idx // 2, idx % 2)
        app_layout.addLayout(grid)
        body_layout.addWidget(app_card)

        # Approved File Search & Browser Card
        file_card = QFrame()
        file_card.setObjectName("glassCard")
        file_layout = QVBoxLayout(file_card)
        file_layout.setContentsMargins(16, 14, 16, 14)
        file_layout.setSpacing(10)

        f_hdr = QLabel("APPROVED FILE SEARCH  ·  PROTECTED FOLDERS (NEXORA / BACKUPS) EXCLUDED")
        f_hdr.setObjectName("sectionHeader")
        file_layout.addWidget(f_hdr)

        controls = QHBoxLayout()
        controls.setSpacing(8)

        self.dir_combo = QComboBox()
        self.dir_combo.addItem("All Approved Folders", "")
        for d in self.settings.allowed_directories_list:
            self.dir_combo.addItem(str(d), str(d))
        controls.addWidget(self.dir_combo)

        self.query_input = QLineEdit()
        self.query_input.setPlaceholderText("Search filename in approved folders…")
        self.query_input.returnPressed.connect(self._on_search)
        controls.addWidget(self.query_input, 1)

        search_btn = QPushButton("Search")
        search_btn.setObjectName("primaryButton")
        search_btn.setCursor(Qt.PointingHandCursor)
        search_btn.clicked.connect(self._on_search)
        controls.addWidget(search_btn)

        browse_btn = QPushButton("List Folder")
        browse_btn.setCursor(Qt.PointingHandCursor)
        browse_btn.clicked.connect(self._on_list_dir)
        controls.addWidget(browse_btn)

        file_layout.addLayout(controls)

        self.file_status_label = QLabel("Select an approved directory to browse or search.")
        self.file_status_label.setObjectName("mutedLabel")
        file_layout.addWidget(self.file_status_label)

        self.results_list = QListWidget()
        self.results_list.setObjectName("historyList")
        self.results_list.setMinimumHeight(200)
        file_layout.addWidget(self.results_list)

        body_layout.addWidget(file_card)
        body_layout.addStretch()

        scroll.setWidget(body)
        root.addWidget(scroll, 1)

    def _on_search(self) -> None:
        query = self.query_input.text().strip()
        directory = self.dir_combo.currentData() or ""
        if not query:
            self._on_list_dir()
            return
        self.file_status_label.setText(f"Searching for '{query}'…")
        self.search_files_requested.emit(query, directory)

    def _on_list_dir(self) -> None:
        directory = self.dir_combo.currentData() or ""
        self.file_status_label.setText("Listing directory…")
        self.list_directory_requested.emit(directory)

    def display_file_results(self, message: str, items: list[dict]) -> None:
        self.file_status_label.setText(message)
        self.results_list.clear()
        for item in items:
            icon = "📁" if item.get("is_directory") else "📄"
            path = item.get("path") or item.get("name", "")
            lw_item = QListWidgetItem(f"  {icon}  {item.get('name', path)}   —   {path}")
            self.results_list.addItem(lw_item)
