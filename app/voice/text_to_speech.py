"""JARVIS AI Text to Speech - Supports Piper TTS with automatic macOS `say` fallback"""
import asyncio
import os
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Optional, Dict, Any
from dataclasses import dataclass
from app.core.config import get_settings
from app.utils.logger import get_logger
from app.utils.error_handler import handle_async_errors

logger = get_logger(__name__)


@dataclass
class TTSResult:
    """Result of text to speech synthesis."""

    success: bool
    message: str
    audio_file: Optional[str] = None
    duration: float = 0.0
    engine_used: str = ""


def clean_text_for_speech(text: str) -> str:
    """Strip Markdown syntax and fenced code blocks so speech sounds natural."""
    # Replace fenced code blocks with a brief spoken note
    cleaned = re.sub(r"```[\s\S]*?```", " (code snippet omitted) ", text)
    # Remove inline code backticks
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    # Remove Markdown links [label](url) -> label
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    # Remove bold/italic/heading markers
    cleaned = re.sub(r"[*_#~>]+", "", cleaned)
    # Collapse whitespace
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


class TextToSpeech:
    """Text to speech using Piper TTS or macOS native `say` command, with overlap protection."""

    def __init__(self):
        self.settings = get_settings()
        self._piper_package_available = False
        self._piper_model_ready = False
        self._piper_issue: Optional[str] = None
        self._piper_voice = None
        self._macos_available = shutil.which("say") is not None
        self._current_process: Optional[asyncio.subprocess.Process] = None
        self._speaking = False
        self._speak_lock: Optional[asyncio.Lock] = None
        self._check_piper()

    def _get_lock(self) -> asyncio.Lock:
        if self._speak_lock is None:
            self._speak_lock = asyncio.Lock()
        return self._speak_lock

    def _check_piper(self) -> None:
        """Check whether Piper TTS library and both model + JSON config files are available."""
        try:
            import piper  # noqa: F401
            self._piper_package_available = True
        except ImportError:
            self._piper_package_available = False
            self._piper_model_ready = False
            self._piper_issue = "piper-tts package not installed"
            logger.info("Piper TTS not available, using macOS say")
            return

        model_path = self.settings.piper_model_path_expanded
        config_path = Path(str(model_path) + ".json")
        if not model_path.exists():
            self._piper_model_ready = False
            self._piper_issue = f"Model file missing: {model_path.name}"
            logger.info(f"Piper model missing ({model_path}); macOS say fallback ready")
        elif not config_path.exists():
            self._piper_model_ready = False
            self._piper_issue = f"Missing Piper config JSON ({config_path.name}); using macOS say fallback"
            logger.info(f"Piper config missing ({config_path}); macOS say fallback ready")
        else:
            self._piper_model_ready = True
            self._piper_issue = None
            logger.info("Piper TTS available and model ready")

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def get_status(self) -> Dict[str, Any]:
        """Return honest TTS capability and runtime status for UI display."""
        self._check_piper()
        configured = self.settings.tts_engine.lower()
        if not self.settings.tts_enabled:
            active = "Disabled"
        elif configured == "piper" and self._piper_model_ready:
            active = "Piper TTS"
        elif self._macos_available:
            active = (
                f"macOS say ({self.settings.tts_voice})"
                if configured != "piper"
                else f"macOS say fallback ({self._piper_issue})"
            )
        else:
            active = "Unavailable"

        return {
            "enabled": bool(self.settings.tts_enabled),
            "configured_engine": configured,
            "active_engine": active,
            "piper_package_available": self._piper_package_available,
            "piper_model_ready": self._piper_model_ready,
            "piper_issue": self._piper_issue,
            "macos_available": self._macos_available,
            "voice": self.settings.tts_voice,
            "rate": self.settings.tts_rate,
            "is_speaking": self._speaking,
        }

    def _load_piper_voice(self):
        """Load and cache the PiperVoice model."""
        if self._piper_voice is not None:
            return self._piper_voice
        from piper import PiperVoice

        model_path = self.settings.piper_model_path_expanded
        self._piper_voice = PiperVoice.load(str(model_path))
        return self._piper_voice

    @handle_async_errors(default_return=TTSResult(success=False, message="TTS failed"))
    async def speak(
        self,
        text: str,
        voice: str = None,
        rate: int = None,
        volume: float = None,
        force: bool = False,
    ) -> TTSResult:
        """Speak text without overlapping prior audio; falls back cleanly to macOS say."""
        if not force and not self.settings.tts_enabled:
            return TTSResult(success=False, message="TTS is disabled in settings")

        spoken_text = clean_text_for_speech(text or "")
        if not spoken_text:
            return TTSResult(success=False, message="Empty text")

        # Stop any active speech before acquiring the lock so overlapping utterances never play together
        self.stop_speaking()

        async with self._get_lock():
            self._speaking = True
            try:
                engine = self.settings.tts_engine.lower()
                if engine == "piper" and self._piper_package_available and self._piper_model_ready:
                    result = await self._speak_piper(spoken_text, voice, rate, volume)
                    if result.success:
                        return result
                    logger.warning(f"Piper failed ({result.message}), falling back to macOS say")

                return await self._speak_macos(spoken_text, voice, rate, volume)
            finally:
                self._speaking = False
                self._current_process = None

    @handle_async_errors(default_return=TTSResult(success=False, message="macOS TTS failed"))
    async def _speak_macos(
        self, text: str, voice: str = None, rate: int = None, volume: float = None
    ) -> TTSResult:
        """Speak using macOS native `say` command."""
        if not self._macos_available:
            return TTSResult(success=False, message="macOS 'say' command not available", engine_used="macos")

        voice = voice or self.settings.tts_voice
        rate = rate or self.settings.tts_rate
        cmd = ["say", "-v", voice, "-r", str(rate), text]

        try:
            logger.debug(f"Speaking with macOS say ({voice}): {text[:60]}...")
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            self._current_process = process
            _, stderr = await process.communicate()

            if process.returncode == 0:
                return TTSResult(success=True, message="Spoken successfully", engine_used="macos")
            elif process.returncode in (-15, -9, 143):
                return TTSResult(success=False, message="Speech stopped", engine_used="macos")
            else:
                error = stderr.decode(errors="replace").strip()
                logger.error(f"macOS say failed: {error}")
                return TTSResult(success=False, message=f"TTS failed: {error}", engine_used="macos")

        except Exception as e:
            logger.error(f"macOS TTS error: {e}")
            return TTSResult(success=False, message=f"TTS error: {e}", engine_used="macos")

    @handle_async_errors(default_return=TTSResult(success=False, message="Piper TTS failed"))
    async def _speak_piper(
        self, text: str, voice: str = None, rate: int = None, volume: float = None
    ) -> TTSResult:
        """Speak using Piper TTS (wave.Wave_write + synthesize_wav + afplay)."""
        tmp_path = None
        try:
            model_path = self.settings.piper_model_path_expanded
            config_path = Path(str(model_path) + ".json")
            if not model_path.exists() or not config_path.exists():
                return TTSResult(
                    success=False,
                    message=f"Piper model or config missing ({model_path.name})",
                    engine_used="piper",
                )

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = tmp.name

            def _synthesize():
                voice_model = self._load_piper_voice()
                with wave.open(tmp_path, "wb") as wav_file:
                    voice_model.synthesize_wav(text, wav_file)

            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, _synthesize)

            process = await asyncio.create_subprocess_exec(
                "afplay",
                tmp_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            self._current_process = process
            _, stderr = await process.communicate()

            if process.returncode == 0:
                return TTSResult(success=True, message="Spoken successfully with Piper", engine_used="piper")
            elif process.returncode in (-15, -9, 143):
                return TTSResult(success=False, message="Speech stopped", engine_used="piper")
            else:
                return TTSResult(
                    success=False,
                    message=f"afplay failed: {stderr.decode(errors='replace').strip()}",
                    engine_used="piper",
                )

        except Exception as e:
            logger.error(f"Piper TTS error: {e}")
            return TTSResult(success=False, message=f"Piper TTS error: {e}", engine_used="piper")
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass

    @handle_async_errors(default_return=TTSResult(success=False, message="Save to file failed"))
    async def save_to_file(self, text: str, output_path: str, voice: str = None, rate: int = None) -> TTSResult:
        """Save speech to audio file."""
        engine = self.settings.tts_engine.lower()
        if engine == "piper" and self._piper_package_available and self._piper_model_ready:
            return await self._save_piper(text, output_path, voice, rate)
        return await self._save_macos(text, output_path, voice, rate)

    async def _save_macos(self, text: str, output_path: str, voice: str = None, rate: int = None) -> TTSResult:
        """Save speech to file using macOS say."""
        voice = voice or self.settings.tts_voice
        rate = rate or self.settings.tts_rate
        cmd = ["say", "-v", voice, "-r", str(rate), "-o", output_path, text]
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await process.communicate()
            if process.returncode == 0:
                return TTSResult(success=True, message=f"Saved to {output_path}", audio_file=output_path, engine_used="macos")
            return TTSResult(success=False, message=f"Save failed: {stderr.decode(errors='replace')}", engine_used="macos")
        except Exception as e:
            return TTSResult(success=False, message=f"Save error: {e}", engine_used="macos")

    async def _save_piper(self, text: str, output_path: str, voice: str = None, rate: int = None) -> TTSResult:
        """Save speech to file using Piper."""
        try:
            def _synth():
                voice_model = self._load_piper_voice()
                with wave.open(output_path, "wb") as wav_file:
                    voice_model.synthesize_wav(text, wav_file)

            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, _synth)
            return TTSResult(success=True, message=f"Saved to {output_path}", audio_file=output_path, engine_used="piper")
        except Exception as e:
            return TTSResult(success=False, message=f"Piper save error: {e}", engine_used="piper")

    def stop_speaking(self) -> bool:
        """Stop currently playing JARVIS speech immediately."""
        stopped = False
        proc = self._current_process
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                stopped = True
            except ProcessLookupError:
                pass
            except Exception as e:
                logger.debug(f"Failed terminating TTS subprocess: {e}")
        self._speaking = False
        return stopped

    def get_available_voices(self) -> list[str]:
        """Get available macOS voices."""
        try:
            result = subprocess.run(
                ["say", "-v", "?"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            voices = []
            for line in result.stdout.strip().split("\n"):
                if line.strip():
                    voice_name = line.split()[0]
                    if voice_name not in voices:
                        voices.append(voice_name)
            return voices or ["Daniel", "Alex", "Samantha", "Victoria"]
        except Exception:
            return ["Daniel", "Alex", "Samantha", "Victoria"]


# Global TTS instance
_tts: TextToSpeech | None = None


def get_text_to_speech() -> TextToSpeech:
    """Get or create global TTS instance."""
    global _tts
    if _tts is None:
        _tts = TextToSpeech()
    return _tts
