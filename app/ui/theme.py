"""JARVIS AI Theme & QSS Generator - Produces valid, concrete PySide6 stylesheets"""

ACCENT_PRESETS = {
    "cyan": {
        "name": "Electric Cyan",
        "primary": "#06B6D4",
        "hover": "#22D3EE",
        "soft": "rgba(6, 182, 212, 0.14)",
        "border": "rgba(34, 211, 238, 0.42)",
        "gradient_end": "#3B82F6",
    },
    "electric_blue": {
        "name": "Electric Blue",
        "primary": "#3B82F6",
        "hover": "#60A5FA",
        "soft": "rgba(59, 130, 246, 0.15)",
        "border": "rgba(96, 165, 250, 0.45)",
        "gradient_end": "#06B6D4",
    },
    "emerald": {
        "name": "Cyber Emerald",
        "primary": "#10B981",
        "hover": "#34D399",
        "soft": "rgba(16, 185, 129, 0.15)",
        "border": "rgba(52, 211, 153, 0.45)",
        "gradient_end": "#06B6D4",
    },
    "violet": {
        "name": "Quantum Violet",
        "primary": "#8B5CF6",
        "hover": "#A78BFA",
        "soft": "rgba(139, 92, 246, 0.15)",
        "border": "rgba(167, 139, 250, 0.45)",
        "gradient_end": "#3B82F6",
    },
}


def build_stylesheet(accent_key: str = "cyan", font_scale: float = 1.0, compact: bool = False) -> str:
    """Build a complete, valid Qt Style Sheet (no unsupported CSS variables)."""
    accent = ACCENT_PRESETS.get(accent_key, ACCENT_PRESETS["cyan"])
    scale = max(0.85, min(1.25, float(font_scale)))
    if compact:
        scale *= 0.94

    def px(base: int) -> int:
        return max(9, int(round(base * scale)))

    p = accent["primary"]
    ph = accent["hover"]
    psoft = accent["soft"]
    pborder = accent["border"]
    pend = accent["gradient_end"]

    return f"""
/* JARVIS AI - Premium Futuristic Dark Navy Theme */

QMainWindow, QWidget#rootWindow {{
    background-color: #070B14;
    color: #E2E8F0;
    font-family: -apple-system, "SF Pro Text", "Inter", "Helvetica Neue", sans-serif;
    font-size: {px(13)}px;
}}

QWidget {{
    color: #E2E8F0;
    font-family: -apple-system, "SF Pro Text", "Inter", "Helvetica Neue", sans-serif;
    font-size: {px(13)}px;
}}

QFrame {{
    border: none;
}}

/* Sidebars & Panels */
QFrame#leftSidebar {{
    background-color: #0B1120;
    border-right: 1px solid #1B2740;
}}

QFrame#rightPanel {{
    background-color: #0B1120;
    border-left: 1px solid #1B2740;
}}

QFrame#topBar {{
    background-color: #090E1A;
    border-bottom: 1px solid #182338;
}}

QWidget#chatCanvas, QScrollArea#chatScroll, QWidget#chatMessagesContainer {{
    background-color: #070B14;
}}

QScrollArea {{
    background-color: transparent;
    border: none;
}}

QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}

QStackedWidget {{
    background-color: #070B14;
}}

/* Glass Cards */
QFrame#glassCard, QFrame#metricCard, QFrame#statusCard, QFrame#toolCard, QFrame#settingsCard {{
    background-color: #0F172A;
    border: 1px solid #1E2D4A;
    border-radius: 12px;
}}

QFrame#glassCard:hover, QFrame#toolCard:hover {{
    border: 1px solid {pborder};
    background-color: #131E36;
}}

QFrame#composerFrame {{
    background-color: #0F172A;
    border: 1px solid #223254;
    border-radius: 14px;
}}

QFrame#composerFrame:focus-within {{
    border: 1px solid {p};
}}

QFrame#voiceDock {{
    background-color: #0C1425;
    border: 1px solid #1D2D4C;
    border-radius: 14px;
}}

QFrame#offlineBanner {{
    background-color: rgba(239, 68, 68, 0.12);
    border: 1px solid rgba(248, 113, 113, 0.4);
    border-radius: 10px;
}}

QFrame#toastBanner {{
    background-color: #111C33;
    border: 1px solid {pborder};
    border-radius: 10px;
}}

/* Typography */
QLabel {{
    background-color: transparent;
    color: #E2E8F0;
}}

QLabel#brandTitle {{
    font-size: {px(18)}px;
    font-weight: 700;
    letter-spacing: 2px;
    color: #F8FAFC;
}}

QLabel#brandSubtitle {{
    font-size: {px(10)}px;
    font-weight: 600;
    letter-spacing: 1.4px;
    color: {ph};
}}

QLabel#sectionHeader {{
    font-size: {px(11)}px;
    font-weight: 700;
    letter-spacing: 1.1px;
    color: #64748B;
}}

QLabel#welcomeGreeting {{
    font-size: {px(28)}px;
    font-weight: 700;
    color: #F8FAFC;
}}

QLabel#welcomeSub {{
    font-size: {px(14)}px;
    color: #94A3B8;
}}

QLabel#chatTitleLabel {{
    font-size: {px(14)}px;
    font-weight: 600;
    color: #F1F5F9;
}}

QLabel#mutedLabel {{
    font-size: {px(12)}px;
    color: #94A3B8;
}}

QLabel#metricValue {{
    font-family: "SF Mono", "JetBrains Mono", "Menlo", monospace;
    font-size: {px(18)}px;
    font-weight: 700;
    color: {ph};
}}

QLabel#metricCaption {{
    font-size: {px(11)}px;
    color: #94A3B8;
}}

QLabel#monoText {{
    font-family: "SF Mono", "JetBrains Mono", "Menlo", monospace;
    font-size: {px(12)}px;
    color: #CBD5E1;
}}

/* Status Pills */
QLabel#statusPillOnline {{
    background-color: rgba(16, 185, 129, 0.14);
    color: #34D399;
    border: 1px solid rgba(52, 211, 153, 0.35);
    border-radius: 10px;
    padding: 3px 10px;
    font-size: {px(11)}px;
    font-weight: 600;
}}

QLabel#statusPillOffline {{
    background-color: rgba(239, 68, 68, 0.14);
    color: #F87171;
    border: 1px solid rgba(248, 113, 113, 0.38);
    border-radius: 10px;
    padding: 3px 10px;
    font-size: {px(11)}px;
    font-weight: 600;
}}

QLabel#securityPill {{
    background-color: {psoft};
    color: {ph};
    border: 1px solid {pborder};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: {px(11)}px;
    font-weight: 600;
}}

QLabel#voiceStateBadge {{
    background-color: #16223A;
    color: {ph};
    border: 1px solid #243658;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: {px(11)}px;
    font-weight: 700;
    letter-spacing: 0.8px;
}}

/* Buttons */
QPushButton {{
    background-color: #131E34;
    color: #E2E8F0;
    border: 1px solid #223254;
    border-radius: 9px;
    padding: 7px 14px;
    font-weight: 500;
    font-size: {px(12)}px;
}}

QPushButton:hover {{
    background-color: #1A2844;
    border-color: {p};
    color: #F8FAFC;
}}

QPushButton:pressed {{
    background-color: #0E1729;
}}

QPushButton:disabled {{
    background-color: #0D1424;
    color: #475569;
    border-color: #162033;
}}

QPushButton#primaryButton {{
    background-color: {p};
    color: #04101B;
    border: none;
    border-radius: 9px;
    padding: 8px 16px;
    font-weight: 700;
}}

QPushButton#primaryButton:hover {{
    background-color: {ph};
    color: #030A12;
}}

QPushButton#primaryButton:disabled {{
    background-color: #1E293B;
    color: #64748B;
}}

QPushButton#ghostButton {{
    background-color: transparent;
    color: #94A3B8;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 6px 10px;
}}

QPushButton#ghostButton:hover {{
    background-color: #16223A;
    color: #F1F5F9;
    border-color: #243658;
}}

QPushButton#iconButton {{
    background-color: #111A2E;
    color: #CBD5E1;
    border: 1px solid #1E2D4A;
    border-radius: 8px;
    padding: 5px 9px;
    font-size: {px(13)}px;
}}

QPushButton#iconButton:hover {{
    border-color: {p};
    color: {ph};
    background-color: #16233D;
}}

QPushButton#dangerButton {{
    background-color: rgba(239, 68, 68, 0.12);
    color: #F87171;
    border: 1px solid rgba(248, 113, 113, 0.4);
    border-radius: 9px;
    padding: 7px 14px;
    font-weight: 600;
}}

QPushButton#dangerButton:hover {{
    background-color: #EF4444;
    color: #FFFFFF;
    border-color: #EF4444;
}}

QPushButton#navButton {{
    background-color: transparent;
    color: #CBD5E1;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 8px 12px;
    text-align: left;
    font-size: {px(13)}px;
    font-weight: 500;
}}

QPushButton#navButton:hover {{
    background-color: #152138;
    color: #F8FAFC;
}}

QPushButton#navButton[active="true"] {{
    background-color: {psoft};
    color: {ph};
    border: 1px solid {pborder};
    font-weight: 600;
}}

QPushButton#promptCard {{
    background-color: #0F172A;
    color: #E2E8F0;
    border: 1px solid #1E2D4A;
    border-radius: 12px;
    padding: 12px 14px;
    text-align: left;
    font-size: {px(12)}px;
}}

QPushButton#promptCard:hover {{
    background-color: #15223B;
    border-color: {p};
    color: #FFFFFF;
}}

QPushButton#micHeroButton {{
    background-color: #13213B;
    color: {ph};
    border: 2px solid {p};
    border-radius: 26px;
    font-size: {px(18)}px;
    font-weight: 700;
}}

QPushButton#micHeroButton:hover {{
    background-color: {psoft};
    border-color: {ph};
}}

QPushButton#micHeroButton[state="listening"] {{
    background-color: #EF4444;
    color: #FFFFFF;
    border: 2px solid #FCA5A5;
}}

QPushButton#micHeroButton[state="processing"] {{
    background-color: #F59E0B;
    color: #0B1120;
    border: 2px solid #FCD34D;
}}

QPushButton#micHeroButton[state="speaking"] {{
    background-color: #10B981;
    color: #04130D;
    border: 2px solid #6EE7B7;
}}

/* Message Bubbles */
QFrame#userBubble {{
    background-color: #122645;
    border: 1px solid {pborder};
    border-radius: 14px;
}}

QFrame#assistantBubble {{
    background-color: #0E1628;
    border: 1px solid #1E2D4A;
    border-radius: 14px;
}}

QFrame#systemBubble {{
    background-color: rgba(15, 23, 42, 0.7);
    border: 1px dashed #243452;
    border-radius: 10px;
}}

QFrame#codeBlockFrame {{
    background-color: #060A12;
    border: 1px solid #1E293B;
    border-radius: 10px;
}}

QLabel#codeHeaderLabel {{
    font-family: "SF Mono", "JetBrains Mono", "Menlo", monospace;
    font-size: {px(11)}px;
    color: #94A3B8;
}}

QPlainTextEdit#codeContent {{
    background-color: #060A12;
    color: #E2E8F0;
    border: none;
    font-family: "SF Mono", "JetBrains Mono", "Menlo", monospace;
    font-size: {px(12)}px;
    selection-background-color: {psoft};
}}

QPushButton#tinyActionBtn {{
    background-color: transparent;
    color: #94A3B8;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 8px;
    font-size: {px(11)}px;
}}

QPushButton#tinyActionBtn:hover {{
    background-color: #182640;
    color: {ph};
    border-color: #243658;
}}

/* Inputs */
QLineEdit, QPlainTextEdit, QTextEdit {{
    background-color: #0B1222;
    color: #F1F5F9;
    border: 1px solid #1F2E4D;
    border-radius: 9px;
    padding: 8px 12px;
    font-size: {px(13)}px;
    selection-background-color: {psoft};
}}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {p};
}}

QPlainTextEdit#chatInput {{
    background-color: transparent;
    border: none;
    color: #F8FAFC;
    font-size: {px(13)}px;
    padding: 6px 4px;
}}

QTextBrowser#messageBody {{
    background-color: transparent;
    border: none;
    padding: 0px;
    color: #E2E8F0;
    font-size: {px(13)}px;
    selection-background-color: {psoft};
}}

/* Conversation List */
QListWidget#historyList {{
    background-color: transparent;
    border: none;
    outline: none;
}}

QListWidget#historyList::item {{
    background-color: transparent;
    border-radius: 9px;
    margin: 2px 0px;
    padding: 0px;
}}

QListWidget#historyList::item:selected {{
    background-color: {psoft};
    border: 1px solid {pborder};
}}

QListWidget#historyList::item:hover {{
    background-color: #141F35;
}}

/* ComboBox, SpinBox, CheckBox, Slider */
QComboBox {{
    background-color: #0B1222;
    color: #F1F5F9;
    border: 1px solid #223254;
    border-radius: 8px;
    padding: 6px 12px;
    min-height: 20px;
}}

QComboBox:hover {{
    border-color: {p};
}}

QComboBox QAbstractItemView {{
    background-color: #0F172A;
    color: #F1F5F9;
    border: 1px solid #223254;
    selection-background-color: {psoft};
    selection-color: {ph};
}}

QCheckBox {{
    spacing: 8px;
    color: #E2E8F0;
}}

QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid #334155;
    background-color: #0B1222;
}}

QCheckBox::indicator:checked {{
    background-color: {p};
    border-color: {p};
}}

QSlider::groove:horizontal {{
    height: 5px;
    background: #1E293B;
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {p};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 8px;
    background: {ph};
}}

/* Progress Bars */
QProgressBar {{
    background-color: #152036;
    border: none;
    border-radius: 4px;
    height: 6px;
    text-align: center;
}}

QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {p}, stop:1 {pend});
    border-radius: 4px;
}}

/* Tabs (Settings) */
QTabWidget::pane {{
    border: 1px solid #1E2D4A;
    border-radius: 12px;
    background-color: #0B1120;
    top: -1px;
}}

QTabBar::tab {{
    background-color: #0F172A;
    color: #94A3B8;
    border: 1px solid #1E2D4A;
    border-bottom: none;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    padding: 9px 18px;
    margin-right: 4px;
    font-weight: 600;
}}

QTabBar::tab:selected {{
    background-color: #0B1120;
    color: {ph};
    border-color: {pborder};
}}

QTabBar::tab:hover:!selected {{
    color: #E2E8F0;
    background-color: #142038;
}}

/* Scrollbars */
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: #233352;
    border-radius: 3px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 7px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: #233352;
    border-radius: 3px;
    min-width: 28px;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* Dialogs */
QDialog, QMessageBox {{
    background-color: #0B1120;
    color: #E2E8F0;
}}
"""
