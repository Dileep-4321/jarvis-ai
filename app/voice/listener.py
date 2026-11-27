"""JARVIS AI Voice Listener - Voice-first Hybrid Wake Word ('Hey JARVIS'), Continuous Mode & Push-to-Talk"""
import asyncio
import os
import re
import time
from collections import deque
import numpy as np
from typing import Optional, Callable, Any
from dataclasses import dataclass
from enum import Enum
from app.core.config import get_settings
from app.voice.audio_manager import AudioManager, get_audio_manager, TARGET_SAMPLE_RATE, TARGET_FRAME_SAMPLES
from app.voice.wake_word import get_wake_word_detector, WakeWordResult
from app.voice.speech_to_text import get_speech_to_text, TranscriptionResult
from app.utils.logger import get_logger
from app.utils.error_handler import VoiceError, handle_async_errors

logger = get_logger(__name__)

# Strict regex for Stage-2 Whisper wake-phrase verification (matches clear "Hey JARVIS" variants only)
_WAKE_PHRASE_RE = re.compile(
    r"\b(?:hey|hi|ok|okay|a)\s*[,.]?\s*(?:jarvis|jarvish|jarves|jarvus|javis)\b[,.!?\s]*(.*)",
    re.IGNORECASE,
)


def match_wake_phrase(transcript: str) -> tuple[bool, str]:
    """Return (matched, trailing_command) if transcript contains a clear 'Hey JARVIS' wake phrase."""
    if not transcript:
        return False, ""
    m = _WAKE_PHRASE_RE.search(transcript.strip())
    if not m:
        return False, ""
    trailing = (m.group(1) or "").strip(" ,.!?-")
    # Only treat trailing text as an immediate command if it has at least 2 real words
    words = [w for w in re.findall(r"[a-zA-Z0-9]+", trailing) if len(w) >= 1]
    return True, (trailing if len(words) >= 2 else "")


class ListenerState(Enum):
    """Voice listener states."""

    IDLE = "idle"
    WAITING_WAKE_WORD = "waiting_wake_word"
    LISTENING = "listening"
    PROCESSING = "processing"
    ERROR = "error"


@dataclass
class VoiceCommand:
    """Recognized voice command."""

    text: str
    confidence: float
    wake_word_detected: bool
    language: str
    rms: float = 0.0
    peak: float = 0.0


class VoiceListener:
    """Voice-first listener with strictly sequential 1280-sample wake-word detection and Whisper STT."""

    def __init__(self, audio_manager: Optional[AudioManager] = None):
        self.settings = get_settings()
        self.audio_manager = audio_manager if audio_manager is not None else get_audio_manager()
        self.wake_word_detector = get_wake_word_detector()
        self.speech_to_text = get_speech_to_text()
        self._state = ListenerState.IDLE
        self._listening = False
        self._continuous_wake_mode = False
        self._processing_audio = False
        self._wake_word_enabled = bool(self.settings.wake_word_enabled)
        self._command_callback: Optional[Callable[[VoiceCommand], Any]] = None
        self._wake_callback: Optional[Callable[[WakeWordResult], Any]] = None
        self._error_callback: Optional[Callable[[str], Any]] = None
        self._state_callback: Optional[Callable[[ListenerState], Any]] = None

        # Utterance capture buffers (at 80ms per 1280-sample frame: 12.5 frames/sec)
        self._audio_buffer: list[np.ndarray] = []
        self._ambient_rms_history: deque[float] = deque(maxlen=40)
        self._ambient_peak_history: deque[float] = deque(maxlen=40)
        self._silence_frames = 0
        self._speech_detected = False
        self._speech_frames = 0
        self._listening_frames_seen = 0
        self._chime_guard_frames = 4     # ~320ms guard so activation chime doesn't trigger speech_detected
        self._adaptive_rms_threshold: float = self.settings.voice_silence_threshold
        self._adaptive_peak_threshold: float = 0.045
        self._max_silence_frames = 17    # ~1.36s silence after speech ends
        self._max_no_speech_frames = 90  # ~7.2s timeout if user says nothing after wake word
        self._min_speech_frames = 4      # ~0.32s minimum speech
        self._max_utterance_frames = 175 # ~14s hard cap
        self._last_error: Optional[str] = None
        self._triggered_by_wake_word = False

        # Stage-2 event-driven Whisper wake-phrase verifier (ZERO CPU during silence)
        self._wake_preroll: deque[np.ndarray] = deque(maxlen=5)  # 400ms pre-roll
        self._wake_burst_frames: list[np.ndarray] = []
        self._wake_burst_speech_frames: int = 0
        self._wake_burst_quiet_frames: int = 0
        self._wake_burst_max_oww: float = 0.0
        self._wake_burst_max_rms: float = 0.0
        self._wake_burst_max_peak: float = 0.0
        self._wake_verify_task: Optional[asyncio.Task] = None
        self._wake_cooldown_until: float = 0.0
        self._stage2_checks: int = 0
        self._stage2_triggers: int = 0

    @property
    def state(self) -> ListenerState:
        return self._state

    @property
    def last_error(self) -> Optional[str]:
        return self._last_error

    @property
    def is_continuous_wake_mode(self) -> bool:
        return self._continuous_wake_mode

    def set_command_callback(self, callback: Callable[[VoiceCommand], Any]) -> None:
        self._command_callback = callback

    def set_wake_callback(self, callback: Callable[[WakeWordResult], Any]) -> None:
        self._wake_callback = callback

    def set_error_callback(self, callback: Callable[[str], Any]) -> None:
        self._error_callback = callback

    def set_state_callback(self, callback: Callable[[ListenerState], Any]) -> None:
        self._state_callback = callback

    def _emit_callback(self, callback: Optional[Callable[..., Any]], arg: Any) -> None:
        if callback is None:
            return
        try:
            if asyncio.iscoroutinefunction(callback):
                loop = asyncio.get_running_loop()
                loop.create_task(callback(arg))
            else:
                callback(arg)
        except Exception as e:
            logger.debug(f"Voice listener callback error: {e}")

    def _set_state(self, state: ListenerState) -> None:
        self._state = state
        logger.info(f"Voice listener state -> {state.value}")
        self._emit_callback(self._state_callback, state)

    def _emit_error(self, message: str) -> None:
        self._last_error = message
        self._emit_callback(self._error_callback, message)

    def enable_wake_word(self, enabled: bool) -> None:
        self._wake_word_enabled = bool(enabled)
        self.settings.wake_word_enabled = self._wake_word_enabled
        logger.info(f"Wake word detection {'enabled' if enabled else 'disabled'}")

    async def _play_activation_chime(self) -> None:
        """Play subtle native macOS activation tone when 'Hey JARVIS' triggers."""
        chime = "/System/Library/Sounds/Tink.aiff"
        if os.path.exists(chime):
            try:
                proc = await asyncio.create_subprocess_exec(
                    "afplay", chime,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await asyncio.wait_for(proc.wait(), timeout=1.5)
            except Exception:
                pass

    @handle_async_errors(default_return=False)
    async def initialize(self) -> bool:
        """Initialize Whisper STT and local openWakeWord detector if models exist."""
        logger.info("Initializing voice listener...")

        if self.wake_word_detector.has_local_models():
            try:
                await self.wake_word_detector.initialize()
            except Exception as e:
                logger.warning(f"Wake word init failed (non-fatal): {e}")

        try:
            await self.speech_to_text.initialize()
        except Exception as e:
            self._last_error = f"Whisper STT unavailable: {e}"
            logger.error(self._last_error)
            return False

        logger.info("Voice listener initialized")
        return True

    @handle_async_errors(default_return=False)
    async def start_wake_word_mode(self) -> bool:
        """Enable continuous low-CPU 'Hey JARVIS' wake-word listening (no continuous Whisper)."""
        if not self.wake_word_detector.is_initialized():
            ok = await self.wake_word_detector.initialize()
            if not ok:
                self._emit_error(self.wake_word_detector.last_error or "Wake word models unavailable.")
                return False

        self._continuous_wake_mode = True
        self._wake_word_enabled = True
        self.wake_word_detector.reset()
        return await self.start_listening(manual_mode=False)

    @handle_async_errors(default_return=False)
    async def stop_wake_word_mode(self) -> bool:
        """Disable continuous wake-word listening and close the microphone completely."""
        self._continuous_wake_mode = False
        return await self.stop_listening(transcribe_buffered=False)

    def _compute_speech_thresholds(self) -> None:
        """Compute speech detection threshold from prior ambient room noise (NOT from initial speech!)."""
        if len(self._ambient_rms_history) >= 5:
            # Use 35th percentile of ambient history so brief vocal spikes don't inflate noise floor
            amb_rms = float(np.percentile(list(self._ambient_rms_history), 35))
            amb_peak = float(np.percentile(list(self._ambient_peak_history), 35))
            self._adaptive_rms_threshold = max(self.settings.voice_silence_threshold, min(0.045, amb_rms * 1.45))
            self._adaptive_peak_threshold = max(0.040, min(0.12, amb_peak * 1.55))
        else:
            self._adaptive_rms_threshold = self.settings.voice_silence_threshold
            self._adaptive_peak_threshold = 0.045
        logger.debug(
            f"Speech thresholds calibrated: rms>={self._adaptive_rms_threshold:.4f}, "
            f"peak>={self._adaptive_peak_threshold:.4f}"
        )

    def _reset_wake_burst(self) -> None:
        self._wake_burst_frames = []
        self._wake_burst_speech_frames = 0
        self._wake_burst_quiet_frames = 0
        self._wake_burst_max_oww = 0.0
        self._wake_burst_max_rms = 0.0
        self._wake_burst_max_peak = 0.0

    def _cancel_wake_verify_task(self) -> None:
        if self._wake_verify_task is not None and not self._wake_verify_task.done():
            self._wake_verify_task.cancel()
        self._wake_verify_task = None

    def _reset_utterance_buffers(self) -> None:
        self._audio_buffer = []
        self._silence_frames = 0
        self._speech_detected = False
        self._speech_frames = 0
        self._listening_frames_seen = 0
        self._compute_speech_thresholds()

    @handle_async_errors(default_return=False)
    async def start_listening(self, manual_mode: bool = True) -> bool:
        """Start listening — either manual Push-to-Talk or low-CPU wake-word armed state."""
        if self._listening:
            if manual_mode and self._state == ListenerState.WAITING_WAKE_WORD:
                self._reset_utterance_buffers()
                self._triggered_by_wake_word = False
                self._set_state(ListenerState.LISTENING)
            return True

        logger.info(f"Starting voice listener (manual_mode={manual_mode})...")
        self._reset_utterance_buffers()
        self._last_error = None
        self._triggered_by_wake_word = False

        self.audio_manager.set_callback(self._on_audio_data)
        started = await self.audio_manager.start_recording()
        if not started:
            self._continuous_wake_mode = False
            self._set_state(ListenerState.ERROR)
            self._emit_error(self.audio_manager._last_error or "Could not access microphone.")
            return False

        self._listening = True
        if not manual_mode and self.wake_word_detector.is_initialized():
            self._set_state(ListenerState.WAITING_WAKE_WORD)
        else:
            self._set_state(ListenerState.LISTENING)
        return True

    @handle_async_errors(default_return=False)
    async def stop_listening(self, transcribe_buffered: bool = False) -> bool:
        """Stop listening cleanly; closes microphone unless returning to continuous wake-word mode."""
        if not self._listening:
            self._set_state(ListenerState.IDLE)
            return True

        logger.info(f"Stopping voice listener (transcribe_buffered={transcribe_buffered})...")
        if transcribe_buffered and self._audio_buffer and not self._processing_audio:
            if not self._continuous_wake_mode:
                self._listening = False
                await self.audio_manager.stop_recording()
                self.audio_manager.set_callback(None)
            await self._process_command(return_to_wake=self._continuous_wake_mode)
            return True

        self._listening = False
        self._continuous_wake_mode = False
        self._cancel_wake_verify_task()
        self._reset_wake_burst()
        self._wake_preroll.clear()
        await self.audio_manager.stop_recording()
        self.audio_manager.set_callback(None)
        self._reset_utterance_buffers()
        self._set_state(ListenerState.IDLE)
        return True

    async def _verify_wake_burst_stage2(
        self,
        burst_audio: np.ndarray,
        oww_max_conf: float,
        burst_max_rms: float,
        burst_max_peak: float,
    ) -> None:
        """Stage-2 fast Whisper verifier for speech bursts missed by openWakeWord (0 CPU during silence)."""
        try:
            self._stage2_checks += 1
            transcript = await self.speech_to_text.transcribe_wake_phrase(
                burst_audio, sample_rate=TARGET_SAMPLE_RATE
            )
            if not transcript:
                return
            matched, trailing_cmd = match_wake_phrase(transcript)
            logger.info(
                f"[WakeWord Stage-2 Check #{self._stage2_checks}] transcript={transcript!r} "
                f"matched={matched} oww_max={oww_max_conf:.4f} rms={burst_max_rms:.4f}"
            )
            if not matched:
                return
            if not self._listening or self._state != ListenerState.WAITING_WAKE_WORD:
                return
            if time.monotonic() < self._wake_cooldown_until:
                return

            self._stage2_triggers += 1
            res = WakeWordResult(
                detected=True,
                confidence=max(0.85, oww_max_conf),
                model_name="hey_jarvis_hybrid_whisper",
                frames_processed=self.wake_word_detector.get_diagnostics().get("frames_processed", 0),
                rms=burst_max_rms,
                peak=burst_max_peak,
                source="whisper_verifier",
                transcript=transcript,
            )
            logger.info(
                f"[WakeWord DETECTED via Stage-2 #{self._stage2_triggers}] "
                f"transcript={transcript!r} oww_max={oww_max_conf:.4f} trailing={trailing_cmd!r}"
            )
            self._on_wake_word_detected(res, immediate_command=trailing_cmd)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.debug(f"Stage-2 wake verifier error: {e}")

    async def _on_audio_data(self, audio_frame: np.ndarray) -> None:
        """Sequential FIFO handler for exact 1280-sample (80ms) 16kHz float32 frames."""
        if not self._listening or self._processing_audio:
            return

        rms = float(np.sqrt(np.mean(audio_frame**2))) if len(audio_frame) else 0.0
        peak = float(np.max(np.abs(audio_frame))) if len(audio_frame) else 0.0

        if self._state == ListenerState.WAITING_WAKE_WORD:
            # Track ambient noise floor continuously while armed
            self._ambient_rms_history.append(rms)
            self._ambient_peak_history.append(peak)

            # Stage 1: Instant openWakeWord inference (~1.4ms/frame)
            result = await self.wake_word_detector.process_audio(audio_frame)
            if result.detected:
                logger.info(
                    f"Wake word 'Hey JARVIS' triggered (Stage-1 openWakeWord)! "
                    f"(confidence={result.confidence:.4f}, rms={rms:.4f}, peak={peak:.4f})"
                )
                self._on_wake_word_detected(result)
                return

            # Stage 2: Event-driven speech-burst detector (runs ONLY on voice bursts, 0 CPU during silence)
            if self.speech_to_text.is_initialized() and time.monotonic() >= self._wake_cooldown_until:
                if len(self._ambient_rms_history) >= 5:
                    amb_rms = float(np.percentile(list(self._ambient_rms_history), 35))
                    amb_peak = float(np.percentile(list(self._ambient_peak_history), 35))
                    burst_rms_gate = max(0.015, min(0.045, amb_rms * 2.1))
                    burst_peak_gate = max(0.045, min(0.14, amb_peak * 2.2))
                else:
                    burst_rms_gate = 0.020
                    burst_peak_gate = 0.055

                is_speech_frame = (rms >= burst_rms_gate) or (peak >= burst_peak_gate)
                if is_speech_frame:
                    if not self._wake_burst_frames and self._wake_preroll:
                        self._wake_burst_frames.extend(self._wake_preroll)
                    self._wake_burst_frames.append(audio_frame)
                    self._wake_burst_speech_frames += 1
                    self._wake_burst_quiet_frames = 0
                    if result.confidence > self._wake_burst_max_oww:
                        self._wake_burst_max_oww = result.confidence
                    if rms > self._wake_burst_max_rms:
                        self._wake_burst_max_rms = rms
                    if peak > self._wake_burst_max_peak:
                        self._wake_burst_max_peak = peak
                else:
                    if self._wake_burst_frames:
                        self._wake_burst_frames.append(audio_frame)
                        self._wake_burst_quiet_frames += 1
                    else:
                        self._wake_preroll.append(audio_frame)

                # Trigger ONE fast Whisper verification once speech burst finishes (240ms pause) or hits 1.92s
                burst_ready = (
                    self._wake_burst_speech_frames >= 4
                    and (self._wake_burst_quiet_frames >= 3 or len(self._wake_burst_frames) >= 24)
                )
                burst_too_short_and_done = (
                    self._wake_burst_frames
                    and self._wake_burst_speech_frames < 4
                    and self._wake_burst_quiet_frames >= 3
                )
                if burst_ready:
                    if self._wake_verify_task is None or self._wake_verify_task.done():
                        burst_audio = np.concatenate(self._wake_burst_frames).astype(np.float32)
                        oww_c = self._wake_burst_max_oww
                        b_rms = self._wake_burst_max_rms
                        b_peak = self._wake_burst_max_peak
                        self._reset_wake_burst()
                        self._wake_verify_task = asyncio.get_running_loop().create_task(
                            self._verify_wake_burst_stage2(burst_audio, oww_c, b_rms, b_peak)
                        )
                    else:
                        self._reset_wake_burst()
                elif burst_too_short_and_done:
                    self._reset_wake_burst()
            else:
                self._wake_preroll.append(audio_frame)
            return

        if self._state == ListenerState.LISTENING:
            self._listening_frames_seen += 1
            # Ignore first ~320ms after activation chime so Tink.aiff never triggers speech_detected on silence
            if self._triggered_by_wake_word and self._listening_frames_seen <= self._chime_guard_frames:
                return

            self._audio_buffer.append(audio_frame)

            is_voice_energy = (rms >= self._adaptive_rms_threshold) or (peak >= self._adaptive_peak_threshold)
            if is_voice_energy:
                self._speech_detected = True
                self._speech_frames += 1
                self._silence_frames = 0
            else:
                if self._speech_detected:
                    self._silence_frames += 1

            # Timeout if user stayed silent after wake word
            if not self._speech_detected and len(self._audio_buffer) >= self._max_no_speech_frames:
                logger.info(
                    f"Listening timed out with no speech detected "
                    f"(frames={len(self._audio_buffer)}, rms_thr={self._adaptive_rms_threshold:.4f})"
                )
                if self._continuous_wake_mode:
                    self._reset_utterance_buffers()
                    self._reset_wake_burst()
                    self.audio_manager.flush_queue()
                    self.wake_word_detector.reset()
                    self._set_state(ListenerState.WAITING_WAKE_WORD)
                else:
                    await self.stop_listening(transcribe_buffered=False)
                    self._emit_error("No speech detected.")
                return

            # End-of-speech or hard utterance cap
            if (
                self._speech_detected
                and self._silence_frames >= self._max_silence_frames
                and self._speech_frames >= self._min_speech_frames
            ) or len(self._audio_buffer) >= self._max_utterance_frames:
                if not self._continuous_wake_mode:
                    self._listening = False
                    await self.audio_manager.stop_recording()
                    self.audio_manager.set_callback(None)
                await self._process_command(return_to_wake=self._continuous_wake_mode)

    def _on_wake_word_detected(self, result: WakeWordResult, immediate_command: str = "") -> None:
        """Handle 'Hey JARVIS' wake word activation: strict single chime + LISTENING transition."""
        now = time.monotonic()
        if self._state != ListenerState.WAITING_WAKE_WORD:
            return
        if now < self._wake_cooldown_until:
            return

        self._wake_cooldown_until = now + 2.0
        self._cancel_wake_verify_task()
        self._reset_wake_burst()
        self._wake_preroll.clear()
        self.wake_word_detector.reset()
        self._triggered_by_wake_word = True
        self._reset_utterance_buffers()
        self._set_state(ListenerState.LISTENING)
        self._emit_callback(self._wake_callback, result)
        try:
            asyncio.get_running_loop().create_task(self._play_activation_chime())
        except Exception:
            pass

        # If user spoke "Hey JARVIS, <command>" in a single breath, dispatch immediately
        if immediate_command:
            logger.info(f"Single-breath wake command detected: {immediate_command!r}")
            cmd = VoiceCommand(
                text=immediate_command,
                confidence=float(result.confidence),
                wake_word_detected=True,
                language="en",
                rms=float(result.rms),
                peak=float(result.peak),
            )
            self._emit_callback(self._command_callback, cmd)
            if self._continuous_wake_mode and self._listening:
                self._reset_utterance_buffers()
                self.audio_manager.flush_queue()
                self._set_state(ListenerState.WAITING_WAKE_WORD)

    async def _process_command(self, return_to_wake: bool = False) -> None:
        """Transcribe captured utterance ONCE with Whisper and emit VoiceCommand or honest error."""
        if self._processing_audio:
            return
        self._processing_audio = True
        self._set_state(ListenerState.PROCESSING)

        try:
            if not self._audio_buffer:
                self._emit_error("No audio captured.")
                return

            audio_data = np.concatenate(self._audio_buffer).astype(np.float32)
            result: TranscriptionResult = await self.speech_to_text.transcribe(
                audio_data, sample_rate=TARGET_SAMPLE_RATE
            )

            if result.text.strip():
                logger.info(
                    f"Transcribed ({result.duration:.1f}s, rms={result.rms:.4f}, peak={result.peak:.4f}): "
                    f"{result.text!r}"
                )
                command = VoiceCommand(
                    text=result.text.strip(),
                    confidence=result.language_probability,
                    wake_word_detected=self._triggered_by_wake_word,
                    language=result.language,
                    rms=result.rms,
                    peak=result.peak,
                )
                self._emit_callback(self._command_callback, command)
            else:
                reason = result.error or "No clear speech recognized."
                logger.info(f"Empty transcription: {reason}")
                self._emit_error(reason)

        except Exception as e:
            logger.error(f"Command processing failed: {e}")
            self._set_state(ListenerState.ERROR)
            self._emit_error(f"Speech recognition error: {e}")

        finally:
            self._reset_utterance_buffers()
            self._reset_wake_burst()
            self._wake_preroll.clear()
            self._triggered_by_wake_word = False
            self._processing_audio = False
            if return_to_wake and self._continuous_wake_mode and self._listening:
                flushed = self.audio_manager.flush_queue()
                if flushed:
                    logger.debug(f"Flushed {flushed} stale audio frames before re-arming wake word")
                self.wake_word_detector.reset()
                self._set_state(ListenerState.WAITING_WAKE_WORD)
            else:
                self._set_state(ListenerState.IDLE)

    async def push_to_talk(self, duration: float = 5.0) -> Optional[VoiceCommand]:
        if self._listening or self._processing_audio:
            return None

        self._set_state(ListenerState.LISTENING)
        try:
            audio_data = await self.audio_manager.record_for_duration(duration)
            if len(audio_data) == 0:
                self._set_state(ListenerState.IDLE)
                self._emit_error("No audio captured from microphone.")
                return None

            self._set_state(ListenerState.PROCESSING)
            result = await self.speech_to_text.transcribe(audio_data, sample_rate=TARGET_SAMPLE_RATE)
            self._set_state(ListenerState.IDLE)

            if result.text.strip():
                return VoiceCommand(
                    text=result.text.strip(),
                    confidence=result.language_probability,
                    wake_word_detected=False,
                    language=result.language,
                    rms=result.rms,
                    peak=result.peak,
                )

            self._emit_error(result.error or "No speech detected.")
            return None

        except Exception as e:
            logger.error(f"Push-to-talk failed: {e}")
            self._set_state(ListenerState.ERROR)
            self._emit_error(str(e))
            raise VoiceError(f"Push-to-talk failed: {e}")

    def get_diagnostics(self) -> dict:
        return {
            "state": self._state.value,
            "listening": self._listening,
            "continuous_wake_mode": self._continuous_wake_mode,
            "adaptive_rms_threshold": self._adaptive_rms_threshold,
            "adaptive_peak_threshold": self._adaptive_peak_threshold,
            "stage2_checks": self._stage2_checks,
            "stage2_triggers": self._stage2_triggers,
            "audio": self.audio_manager.get_diagnostics(),
            "wake_word": self.wake_word_detector.get_diagnostics(),
            "stt_initialized": self.speech_to_text.is_initialized(),
        }

    def is_listening(self) -> bool:
        return self._listening

    async def shutdown(self) -> None:
        self._continuous_wake_mode = False
        await self.stop_listening(transcribe_buffered=False)
        await self.wake_word_detector.shutdown()
        await self.speech_to_text.shutdown()
        logger.info("Voice listener shutdown")


_voice_listener: VoiceListener | None = None


def get_voice_listener() -> VoiceListener:
    global _voice_listener
    if _voice_listener is None:
        _voice_listener = VoiceListener()
    return _voice_listener
