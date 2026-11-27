"""JARVIS AI Settings Screen - General, AI, Voice, Appearance, and Security"""
from typing import Optional
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QTabWidget,
    QFrame,
    QLabel,
    QLineEdit,
    QComboBox,
    QCheckBox,
    QSlider,
    QPushButton,
    QScrollArea,
    QPlainTextEdit,
)

from app.core.config import get_settings
from app.core.permissions import get_permission_manager
from app.voice.audio_manager import get_audio_manager
from app.voice.text_to_speech import get_text_to_speech
from app.ui.theme import ACCENT_PRESETS
from app.utils.logger import get_logger

logger = get_logger(__name__)


class SettingsScreen(QWidget):
    """Full-featured, non-secret settings view for JARVIS AI."""

    back_requested = Signal()
    settings_saved = Signal()
    retry_ollama_requested = Signal()
    test_mic_requested = Signal()
    test_tts_requested = Signal()
    stop_tts_requested = Signal()
    appearance_changed = Signal(str, float, bool)  # accent, font_scale, compact

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.settings = get_settings()
        self.perm_manager = get_permission_manager()
        self.audio_manager = get_audio_manager()
        self.tts = get_text_to_speech()
        self._setup_ui()
        self.refresh_dynamic_status()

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

        title = QLabel("Settings")
        title.setStyleSheet("font-size:20px;font-weight:700;color:#F8FAFC;")
        header.addWidget(title)
        header.addStretch()

        self.save_status_label = QLabel("")
        self.save_status_label.setStyleSheet("color:#34D399;font-size:12px;")
        header.addWidget(self.save_status_label)

        save_btn = QPushButton("Save Changes")
        save_btn.setObjectName("primaryButton")
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.clicked.connect(self._on_save)
        header.addWidget(save_btn)
        root.addLayout(header)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(self._wrap_scroll(self._build_general_tab()), "General")
        self.tabs.addTab(self._wrap_scroll(self._build_ai_tab()), "AI")
        self.tabs.addTab(self._wrap_scroll(self._build_voice_tab()), "Voice")
        self.tabs.addTab(self._wrap_scroll(self._build_appearance_tab()), "Appearance")
        self.tabs.addTab(self._wrap_scroll(self._build_security_tab()), "Security")
        root.addWidget(self.tabs, 1)

    @staticmethod
    def _wrap_scroll(widget: QWidget) -> QScrollArea:
        widget.setObjectName("settingsScrollBody")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet(
            "QScrollArea { background-color:#0B1120; border:none; } "
            "QWidget#settingsScrollBody { background-color:#0B1120; }"
        )
        scroll.viewport().setObjectName("settingsViewport")
        scroll.viewport().setStyleSheet("QWidget#settingsViewport { background-color:#0B1120; }")
        scroll.setWidget(widget)
        return scroll

    @staticmethod
    def _make_card(title: str) -> tuple[QFrame, QFormLayout]:
        card = QFrame()
        card.setObjectName("settingsCard")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)
        hdr = QLabel(title.upper())
        hdr.setObjectName("sectionHeader")
        outer.addWidget(hdr)
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        outer.addLayout(form)
        return card, form

    def _build_general_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        card, form = self._make_card("Assistant Identity & Startup")
        self.assistant_name_input = QLineEdit(self.settings.app_name)
        form.addRow("Assistant Name:", self.assistant_name_input)

        self.start_behavior_combo = QComboBox()
        self.start_behavior_combo.addItem("Show Welcome Screen", "welcome")
        self.start_behavior_combo.addItem("Restore Last Conversation", "last_chat")
        idx = self.start_behavior_combo.findData(self.settings.ui_start_behavior)
        if idx >= 0:
            self.start_behavior_combo.setCurrentIndex(idx)
        form.addRow("Startup Behavior:", self.start_behavior_combo)

        self.memory_enabled_chk = QCheckBox("Save conversations persistently in SQLite memory")
        self.memory_enabled_chk.setChecked(self.settings.memory_enabled)
        form.addRow("Memory:", self.memory_enabled_chk)

        self.animations_chk = QCheckBox("Enable subtle waveform && orb animations")
        self.animations_chk.setChecked(self.settings.ui_animations_enabled)
        form.addRow("Animations:", self.animations_chk)

        self.compact_chk = QCheckBox("Compact interface density")
        self.compact_chk.setChecked(self.settings.ui_compact_mode)
        form.addRow("Density:", self.compact_chk)

        layout.addWidget(card)
        layout.addStretch()
        return page

    def _build_ai_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        card, form = self._make_card("Local Ollama Inference")

        status_row = QHBoxLayout()
        self.ollama_status_pill = QLabel("Checking…")
        self.ollama_status_pill.setObjectName("statusPillOffline")
        status_row.addWidget(self.ollama_status_pill)
        status_row.addStretch()
        self.retry_ai_btn = QPushButton("Retry Connection")
        self.retry_ai_btn.setCursor(Qt.PointingHandCursor)
        self.retry_ai_btn.clicked.connect(self.retry_ollama_requested.emit)
        status_row.addWidget(self.retry_ai_btn)
        form.addRow("Connection Status:", status_row)

        self.ollama_host_input = QLineEdit(self.settings.ollama_host)
        form.addRow("Ollama Host:", self.ollama_host_input)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(False)
        self.model_combo.addItem(self.settings.ollama_model)
        form.addRow("Active Model:", self.model_combo)

        self.model_avail_label = QLabel("Checking local model availability…")
        self.model_avail_label.setWordWrap(True)
        self.model_avail_label.setObjectName("mutedLabel")
        form.addRow("Model Availability:", self.model_avail_label)

        note = QLabel(
            "Default model is llama3.2:3b (optimized for 8GB Apple Silicon). "
            "JARVIS never downloads large models without your explicit command."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#64748B;font-size:12px;")
        form.addRow("", note)

        layout.addWidget(card)
        layout.addStretch()
        return page

    def _build_voice_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        mic_card, mic_form = self._make_card("Microphone & Speech Recognition (Whisper)")

        self.mic_combo = QComboBox()
        mic_form.addRow("Input Microphone:", self.mic_combo)

        mic_test_row = QHBoxLayout()
        self.test_mic_btn = QPushButton("Test Microphone (1.5s)")
        self.test_mic_btn.setCursor(Qt.PointingHandCursor)
        self.test_mic_btn.clicked.connect(self.test_mic_requested.emit)
        mic_test_row.addWidget(self.test_mic_btn)
        self.mic_test_result = QLabel("Not tested yet")
        self.mic_test_result.setObjectName("mutedLabel")
        mic_test_row.addWidget(self.mic_test_result, 1)
        mic_form.addRow("Diagnostics:", mic_test_row)

        ptt_info = QLabel(
            "Shortcut: Press Ctrl+L or click the Microphone button to start/stop voice capture.\n"
            "Press Esc to cancel. Whisper runs locally (base.en, int8) at 16 kHz mono float32.\n"
            "Empty or ambient-only audio is honestly rejected — text chat always stays available."
        )
        ptt_info.setWordWrap(True)
        ptt_info.setStyleSheet("color:#94A3B8;font-size:12px;")
        mic_form.addRow("Push-to-Talk:", ptt_info)

        self.wake_word_chk = QCheckBox("Enable experimental openWakeWord ('Hey Jarvis') mode")
        self.wake_word_chk.setChecked(self.settings.wake_word_enabled)
        mic_form.addRow("Wake Word:", self.wake_word_chk)

        layout.addWidget(mic_card)

        tts_card, tts_form = self._make_card("Text-to-Speech (Piper & macOS Say)")

        self.tts_enabled_chk = QCheckBox("Automatically speak JARVIS responses")
        self.tts_enabled_chk.setChecked(self.settings.tts_enabled)
        tts_form.addRow("Voice Output:", self.tts_enabled_chk)

        self.tts_engine_combo = QComboBox()
        self.tts_engine_combo.addItem("macOS Native (say)", "macos")
        self.tts_engine_combo.addItem("Piper Neural TTS (with macOS fallback)", "piper")
        eidx = self.tts_engine_combo.findData(self.settings.tts_engine.lower())
        if eidx >= 0:
            self.tts_engine_combo.setCurrentIndex(eidx)
        tts_form.addRow("TTS Engine:", self.tts_engine_combo)

        self.tts_voice_combo = QComboBox()
        voices = self.tts.get_available_voices()
        preferred = ["Daniel", "Samantha", "Alex", "Victoria", "Karen", "Moira"]
        ordered = [v for v in preferred if v in voices] + [v for v in voices if v not in preferred]
        self.tts_voice_combo.addItems(ordered[:40])
        vidx = self.tts_voice_combo.findText(self.settings.tts_voice)
        if vidx >= 0:
            self.tts_voice_combo.setCurrentIndex(vidx)
        tts_form.addRow("macOS Voice:", self.tts_voice_combo)

        rate_row = QHBoxLayout()
        self.tts_rate_slider = QSlider(Qt.Horizontal)
        self.tts_rate_slider.setRange(120, 260)
        self.tts_rate_slider.setValue(int(self.settings.tts_rate))
        self.tts_rate_label = QLabel(f"{self.settings.tts_rate} WPM")
        self.tts_rate_slider.valueChanged.connect(lambda v: self.tts_rate_label.setText(f"{v} WPM"))
        rate_row.addWidget(self.tts_rate_slider, 1)
        rate_row.addWidget(self.tts_rate_label)
        tts_form.addRow("Speaking Rate:", rate_row)

        self.tts_status_label = QLabel("")
        self.tts_status_label.setWordWrap(True)
        self.tts_status_label.setObjectName("mutedLabel")
        tts_form.addRow("TTS Status:", self.tts_status_label)

        tts_btns = QHBoxLayout()
        test_tts_btn = QPushButton("Test Voice")
        test_tts_btn.clicked.connect(self.test_tts_requested.emit)
        stop_tts_btn = QPushButton("Stop Speaking")
        stop_tts_btn.setObjectName("dangerButton")
        stop_tts_btn.clicked.connect(self.stop_tts_requested.emit)
        tts_btns.addWidget(test_tts_btn)
        tts_btns.addWidget(stop_tts_btn)
        tts_btns.addStretch()
        tts_form.addRow("Playback:", tts_btns)

        layout.addWidget(tts_card)
        layout.addStretch()
        return page

    def _build_appearance_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        card, form = self._make_card("Theme, Accent & Layout")

        theme_lbl = QLabel("Dark Navy Futuristic (optimized for high-contrast readability)")
        theme_lbl.setObjectName("mutedLabel")
        form.addRow("Theme:", theme_lbl)

        self.accent_combo = QComboBox()
        for key, preset in ACCENT_PRESETS.items():
            self.accent_combo.addItem(preset["name"], key)
        aidx = self.accent_combo.findData(self.settings.ui_accent_color)
        if aidx >= 0:
            self.accent_combo.setCurrentIndex(aidx)
        self.accent_combo.currentIndexChanged.connect(self._emit_live_appearance)
        form.addRow("Accent Color:", self.accent_combo)

        scale_row = QHBoxLayout()
        self.font_scale_slider = QSlider(Qt.Horizontal)
        self.font_scale_slider.setRange(85, 120)
        self.font_scale_slider.setValue(int(round(self.settings.ui_font_scale * 100)))
        self.font_scale_label = QLabel(f"{int(round(self.settings.ui_font_scale * 100))}%")
        self.font_scale_slider.valueChanged.connect(self._on_font_scale_change)
        scale_row.addWidget(self.font_scale_slider, 1)
        scale_row.addWidget(self.font_scale_label)
        form.addRow("Font Scaling:", scale_row)

        self.sidebar_collapsed_chk = QCheckBox("Start with left sidebar collapsed")
        self.sidebar_collapsed_chk.setChecked(self.settings.ui_sidebar_collapsed)
        form.addRow("Sidebar:", self.sidebar_collapsed_chk)

        self.right_collapsed_chk = QCheckBox("Start with right system info panel collapsed")
        self.right_collapsed_chk.setChecked(self.settings.ui_right_panel_collapsed)
        form.addRow("Info Panel:", self.right_collapsed_chk)

        layout.addWidget(card)
        layout.addStretch()
        return page

    def _build_security_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        policy_card, pform = self._make_card("Three-Tier Permission Enforcement (Backend Authoritative)")
        summary = self.perm_manager.get_security_summary()

        tiers = QLabel(
            f"<b>LEVEL 1 · SAFE</b> (auto-allowed): {', '.join(summary['levels']['SAFE'])}\n\n"
            f"<b>LEVEL 2 · CONFIRM</b> (requires explicit dialog): {', '.join(summary['levels']['CONFIRM'])}\n\n"
            f"<b>LEVEL 3 · RESTRICTED</b> (hard-blocked): {', '.join(summary['levels']['RESTRICTED'])}"
        )
        tiers.setWordWrap(True)
        tiers.setTextFormat(Qt.RichText)
        tiers.setStyleSheet("color:#CBD5E1;line-height:1.45;")
        pform.addRow("Active Policy:", tiers)

        self.allowed_dirs_view = QLabel("\n".join(summary["allowed_directories"]) or "None")
        self.allowed_dirs_view.setObjectName("monoText")
        self.allowed_dirs_view.setWordWrap(True)
        pform.addRow("Approved Folders:", self.allowed_dirs_view)

        self.protected_dirs_view = QLabel("\n".join(summary["protected_directories"]))
        self.protected_dirs_view.setStyleSheet(
            "font-family:'SF Mono',Menlo,monospace;font-size:12px;color:#F87171;"
        )
        self.protected_dirs_view.setWordWrap(True)
        pform.addRow("Protected (Blocked):", self.protected_dirs_view)

        self.allowed_apps_view = QLabel(", ".join(summary["allowed_apps"]))
        self.allowed_apps_view.setWordWrap(True)
        self.allowed_apps_view.setObjectName("monoText")
        pform.addRow("Approved Apps:", self.allowed_apps_view)

        self.confirm_create_chk = QCheckBox("Require confirmation before creating files/folders")
        self.confirm_create_chk.setChecked(self.settings.confirm_file_creation)
        pform.addRow("Confirmations:", self.confirm_create_chk)

        self.confirm_modify_chk = QCheckBox("Require confirmation before modifying or moving files")
        self.confirm_modify_chk.setChecked(self.settings.confirm_file_modification)
        pform.addRow("", self.confirm_modify_chk)

        self.confirm_close_chk = QCheckBox("Require confirmation before closing applications")
        self.confirm_close_chk.setChecked(self.settings.confirm_app_close)
        pform.addRow("", self.confirm_close_chk)

        layout.addWidget(policy_card)

        audit_card, aform = self._make_card("Security Audit Log (Current Session)")
        self.audit_view = QPlainTextEdit()
        self.audit_view.setReadOnly(True)
        self.audit_view.setObjectName("codeContent")
        self.audit_view.setMinimumHeight(130)
        aform.addRow(self.audit_view)
        layout.addWidget(audit_card)
        layout.addStretch()
        return page

    def _on_font_scale_change(self, val: int) -> None:
        self.font_scale_label.setText(f"{val}%")
        self._emit_live_appearance()

    def _emit_live_appearance(self) -> None:
        accent = self.accent_combo.currentData() or "cyan"
        scale = self.font_scale_slider.value() / 100.0
        self.appearance_changed.emit(accent, scale, self.compact_chk.isChecked())

    def update_ollama_status(self, status: dict) -> None:
        connected = bool(status.get("connected"))
        model = status.get("model", self.settings.ollama_model)
        available = status.get("available_models", []) or []
        model_ok = bool(status.get("model_available"))

        if connected:
            self.ollama_status_pill.setText("ONLINE")
            self.ollama_status_pill.setObjectName("statusPillOnline")
        else:
            self.ollama_status_pill.setText("OFFLINE")
            self.ollama_status_pill.setObjectName("statusPillOffline")
        self.ollama_status_pill.style().unpolish(self.ollama_status_pill)
        self.ollama_status_pill.style().polish(self.ollama_status_pill)

        # Populate model combo without losing configured model
        current = self.settings.ollama_model
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        seen = []
        for m in [current] + available:
            if m and m not in seen:
                seen.append(m)
                self.model_combo.addItem(m)
        self.model_combo.setCurrentText(current)
        self.model_combo.blockSignals(False)

        if not connected:
            self.model_avail_label.setText(status.get("error") or "Ollama server offline.")
            self.model_avail_label.setStyleSheet("color:#F87171;font-size:12px;")
        elif model_ok:
            self.model_avail_label.setText(
                f"✓ Model '{model}' is installed locally ({len(available)} model(s) available)."
            )
            self.model_avail_label.setStyleSheet("color:#34D399;font-size:12px;")
        else:
            self.model_avail_label.setText(
                f"⚠ Model '{model}' not found locally. Run: ollama pull {model}"
            )
            self.model_avail_label.setStyleSheet("color:#FBBF24;font-size:12px;")

    def update_mic_test_result(self, result: dict) -> None:
        if result.get("success"):
            self.mic_test_result.setText(
                f"✓ OK · {result.get('device')} · RMS {result.get('rms', 0):.4f} · Peak {result.get('peak', 0):.4f}"
            )
            self.mic_test_result.setStyleSheet("color:#34D399;font-size:12px;")
        else:
            self.mic_test_result.setText(f"✕ {result.get('message', 'Microphone test failed')}")
            self.mic_test_result.setStyleSheet("color:#F87171;font-size:12px;")

    def refresh_dynamic_status(self) -> None:
        """Refresh microphone device list, TTS status, and security audit log."""
        devices = self.audio_manager.list_devices()
        self.mic_combo.clear()
        for d in devices:
            label = f"[{d['index']}] {d['name']} ({int(d['sample_rate'])} Hz)"
            if d.get("is_default"):
                label += " · Default"
            self.mic_combo.addItem(label, d["index"])
        midx = self.mic_combo.findData(self.settings.microphone_device_index)
        if midx >= 0:
            self.mic_combo.setCurrentIndex(midx)

        tts_info = self.tts.get_status()
        self.tts_status_label.setText(f"Active engine: {tts_info['active_engine']}")

        logs = self.perm_manager.get_audit_log(40)
        if logs:
            lines = [f"{e['timestamp']} | {e['level'].upper():12s} | {e['command']} -> {e['outcome']} {e['details']}" for e in logs]
            self.audit_view.setPlainText("\n".join(lines))
        else:
            self.audit_view.setPlainText("No privileged actions executed yet in this session.")

    def _on_save(self) -> None:
        """Apply changes to settings and safely persist non-secret keys to .env."""
        self.settings.app_name = self.assistant_name_input.text().strip() or "JARVIS AI"
        self.settings.ui_start_behavior = self.start_behavior_combo.currentData() or "welcome"
        self.settings.memory_enabled = self.memory_enabled_chk.isChecked()
        self.settings.ui_animations_enabled = self.animations_chk.isChecked()
        self.settings.ui_compact_mode = self.compact_chk.isChecked()

        self.settings.ollama_host = self.ollama_host_input.text().strip() or "http://localhost:11434"
        selected_model = self.model_combo.currentText().strip()
        if selected_model:
            self.settings.ollama_model = selected_model

        mic_idx = self.mic_combo.currentData()
        if mic_idx is not None:
            self.audio_manager.set_device(int(mic_idx))

        self.settings.wake_word_enabled = self.wake_word_chk.isChecked()
        self.settings.tts_enabled = self.tts_enabled_chk.isChecked()
        self.settings.tts_engine = self.tts_engine_combo.currentData() or "macos"
        self.settings.tts_voice = self.tts_voice_combo.currentText() or "Daniel"
        self.settings.tts_rate = int(self.tts_rate_slider.value())

        self.settings.ui_accent_color = self.accent_combo.currentData() or "cyan"
        self.settings.ui_font_scale = self.font_scale_slider.value() / 100.0
        self.settings.ui_sidebar_collapsed = self.sidebar_collapsed_chk.isChecked()
        self.settings.ui_right_panel_collapsed = self.right_collapsed_chk.isChecked()

        self.settings.confirm_file_creation = self.confirm_create_chk.isChecked()
        self.settings.confirm_file_modification = self.confirm_modify_chk.isChecked()
        self.settings.confirm_app_close = self.confirm_close_chk.isChecked()

        try:
            self.settings.save_to_env()
            self.save_status_label.setText("Saved ✓")
        except Exception as e:
            logger.error(f"Failed saving settings: {e}")
            self.save_status_label.setText(f"Save error: {e}")

        self.refresh_dynamic_status()
        self.settings_saved.emit()
