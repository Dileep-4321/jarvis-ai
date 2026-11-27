"""JARVIS AI Configuration Management"""
from pathlib import Path
from typing import Optional, Dict, Any
from pydantic_settings import BaseSettings, SettingsConfigDict


# Project root directory (~/JARVIS_AI)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "JARVIS AI"
    app_version: str = "1.0.0"
    debug: bool = False

    # AI Model (Ollama)
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"
    ollama_timeout: int = 120

    # Voice Settings
    wake_word: str = "hey_jarvis"
    wake_word_sensitivity: float = 0.30
    wake_word_enabled: bool = False
    microphone_device_index: int = 0
    sample_rate: int = 16000
    channels: int = 1
    chunk_size: int = 1280
    voice_ptt_duration: float = 6.0
    voice_silence_threshold: float = 0.016

    # Speech Recognition
    whisper_model: str = "base.en"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"

    # Text to Speech
    tts_enabled: bool = True
    tts_engine: str = "macos"
    tts_voice: str = "Daniel"
    tts_rate: int = 180
    tts_volume: float = 1.0
    piper_model_path: str = "assets/voices/en_US-lessac-medium.onnx"

    # UI Settings
    ui_theme: str = "dark"
    ui_accent_color: str = "cyan"  # cyan, electric_blue, emerald, violet
    ui_font_scale: float = 1.0
    ui_animations_enabled: bool = True
    ui_compact_mode: bool = False
    ui_sidebar_collapsed: bool = False
    ui_right_panel_collapsed: bool = False
    ui_auto_restore_last_chat: bool = True
    ui_start_behavior: str = "welcome"  # welcome, last_chat
    ui_window_width: int = 1320
    ui_window_height: int = 840

    # Permissions
    allowed_apps: str = "Safari,Google Chrome,Visual Studio Code,Terminal,Finder,Calculator,System Settings"
    allowed_directories: str = "~/Desktop,~/Documents,~/Downloads,~/Projects"
    confirm_file_creation: bool = True
    confirm_file_modification: bool = True
    confirm_app_close: bool = True

    # Memory
    memory_enabled: bool = True
    memory_max_history: int = 100
    memory_db_path: str = "data/jarvis.db"

    # Web Search
    web_search_enabled: bool = True
    web_search_provider: str = "duckduckgo"

    # Screen Understanding
    screen_understanding_enabled: bool = False
    vision_model: str = "llava:7b"

    # Logging
    log_level: str = "INFO"
    log_file: str = "logs/jarvis.log"

    def _resolve_project_path(self, raw_path: str) -> Path:
        """Resolve a path relative to PROJECT_ROOT unless absolute or home-relative."""
        p = Path(raw_path).expanduser()
        if not p.is_absolute():
            p = PROJECT_ROOT / p
        return p

    @property
    def allowed_apps_list(self) -> list[str]:
        """Get list of allowed applications."""
        return [app.strip() for app in self.allowed_apps.split(",") if app.strip()]

    @property
    def allowed_directories_list(self) -> list[Path]:
        """Get list of allowed directories (expanded)."""
        dirs = []
        for d in self.allowed_directories.split(","):
            d = d.strip()
            if d:
                expanded = Path(d).expanduser()
                if expanded.exists():
                    dirs.append(expanded)
        return dirs

    @property
    def protected_directories_list(self) -> list[Path]:
        """Directories that are strictly protected and never accessible by JARVIS."""
        protected = [
            Path("~/Desktop/NEXORA").expanduser(),
            Path("~/Desktop/JARVIS_Backup").expanduser(),
            Path("~/JARVIS_AI_V2").expanduser(),
        ]
        return [p.resolve() for p in protected]

    @property
    def memory_db_path_expanded(self) -> Path:
        """Get expanded memory database path."""
        return self._resolve_project_path(self.memory_db_path)

    @property
    def piper_model_path_expanded(self) -> Path:
        """Get expanded Piper model path."""
        return self._resolve_project_path(self.piper_model_path)

    @property
    def log_file_expanded(self) -> Path:
        """Get expanded log file path."""
        return self._resolve_project_path(self.log_file)

    @property
    def env_file_path(self) -> Path:
        """Path to the active .env file."""
        return PROJECT_ROOT / ".env"

    def save_to_env(self, updates: Dict[str, Any] | None = None) -> bool:
        """Safely persist non-secret settings into .env while preserving comments and unknown keys."""
        env_path = self.env_file_path
        safe_keys = {
            "APP_NAME": self.app_name,
            "OLLAMA_HOST": self.ollama_host,
            "OLLAMA_MODEL": self.ollama_model,
            "MICROPHONE_DEVICE_INDEX": str(self.microphone_device_index),
            "WAKE_WORD_SENSITIVITY": str(self.wake_word_sensitivity),
            "WAKE_WORD_ENABLED": str(self.wake_word_enabled).lower(),
            "TTS_ENABLED": str(self.tts_enabled).lower(),
            "TTS_ENGINE": self.tts_engine,
            "TTS_VOICE": self.tts_voice,
            "TTS_RATE": str(self.tts_rate),
            "UI_THEME": self.ui_theme,
            "UI_ACCENT_COLOR": self.ui_accent_color,
            "UI_FONT_SCALE": str(self.ui_font_scale),
            "UI_ANIMATIONS_ENABLED": str(self.ui_animations_enabled).lower(),
            "UI_COMPACT_MODE": str(self.ui_compact_mode).lower(),
            "UI_SIDEBAR_COLLAPSED": str(self.ui_sidebar_collapsed).lower(),
            "UI_RIGHT_PANEL_COLLAPSED": str(self.ui_right_panel_collapsed).lower(),
            "UI_START_BEHAVIOR": self.ui_start_behavior,
            "ALLOWED_APPS": self.allowed_apps,
            "ALLOWED_DIRECTORIES": self.allowed_directories,
            "CONFIRM_FILE_CREATION": str(self.confirm_file_creation).lower(),
            "CONFIRM_FILE_MODIFICATION": str(self.confirm_file_modification).lower(),
            "CONFIRM_APP_CLOSE": str(self.confirm_app_close).lower(),
            "MEMORY_ENABLED": str(self.memory_enabled).lower(),
            "MEMORY_MAX_HISTORY": str(self.memory_max_history),
        }
        if updates:
            for k, v in updates.items():
                key_upper = k.upper()
                if key_upper in safe_keys:
                    safe_keys[key_upper] = str(v)

        existing_lines: list[str] = []
        if env_path.exists():
            existing_lines = env_path.read_text(encoding="utf-8").splitlines()

        updated_keys: set[str] = set()
        new_lines: list[str] = []
        for line in existing_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in line:
                new_lines.append(line)
                continue
            key_part = line.split("=", 1)[0].strip().upper()
            if key_part in safe_keys:
                new_lines.append(f"{key_part}={safe_keys[key_part]}")
                updated_keys.add(key_part)
            else:
                new_lines.append(line)

        missing_keys = [k for k in safe_keys if k not in updated_keys]
        if missing_keys:
            if new_lines and new_lines[-1].strip():
                new_lines.append("")
            new_lines.append("# Updated UI & Assistant Preferences")
            for k in missing_keys:
                new_lines.append(f"{k}={safe_keys[k]}")

        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        return True


_settings: Optional[Settings] = None


def get_settings() -> Settings:
    """Get or create global settings instance."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    """Reset settings (useful for testing)."""
    global _settings
    _settings = None
