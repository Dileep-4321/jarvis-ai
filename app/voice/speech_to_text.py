"""JARVIS AI Speech to Text - Uses faster-whisper for local transcription"""
import asyncio
import re
import threading
import numpy as np
from typing import Optional
from dataclasses import dataclass, field
from faster_whisper import WhisperModel
from app.core.config import get_settings
from app.voice.audio_manager import resample_audio, TARGET_SAMPLE_RATE
from app.utils.logger import get_logger
from app.utils.error_handler import VoiceError, handle_async_errors

logger = get_logger(__name__)

# Known Whisper hallucination phrases produced on silence/ambient noise
_LOW_ENERGY_HALLUCINATIONS = {
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "you",
    "you.",
    "bye",
    "bye.",
    "goodbye",
    "goodbye.",
    "hmm",
    "uh",
    "um",
    "...",
    ".",
}


@dataclass
class TranscriptionResult:
    """Result of speech transcription."""

    text: str
    language: str
    language_probability: float
    duration: float
    segments: list = field(default_factory=list)
    rms: float = 0.0
    peak: float = 0.0
    error: Optional[str] = None


class SpeechToText:
    """Speech to text using faster-whisper with strict audio validation and anti-hallucination guards."""

    # Minimum audio energy required to attempt speech recognition
    MIN_AUDIO_SECONDS = 0.25
    MIN_RMS_THRESHOLD = 0.005
    MIN_PEAK_THRESHOLD = 0.015

    def __init__(self):
        self.settings = get_settings()
        self._model: Optional[WhisperModel] = None
        self._initialized = False
        self._last_error: Optional[str] = None
        self._infer_lock = threading.Lock()

    async def initialize(self) -> bool:
        """Initialize the Whisper model."""
        if self._initialized and self._model is not None:
            return True
        try:
            logger.info(
                f"Loading Whisper model: {self.settings.whisper_model} "
                f"(device={self.settings.whisper_device}, compute={self.settings.whisper_compute_type})"
            )
            loop = asyncio.get_running_loop()

            self._model = await loop.run_in_executor(
                None,
                lambda: WhisperModel(
                    self.settings.whisper_model,
                    device=self.settings.whisper_device,
                    compute_type=self.settings.whisper_compute_type,
                ),
            )

            self._initialized = True
            self._last_error = None
            logger.info("Speech to text initialized successfully")
            return True

        except Exception as e:
            self._last_error = str(e)
            logger.error(f"Speech to text initialization failed: {e}")
            raise VoiceError(f"STT initialization failed: {e}")

    def _prepare_audio(self, audio_data: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> tuple[np.ndarray, float, float]:
        """Convert audio into clean 1D contiguous float32 at 16kHz and measure RMS/peak."""
        arr = np.asarray(audio_data)
        if arr.ndim > 1:
            arr = np.mean(arr, axis=1)
        arr = arr.flatten()

        # Normalize integer PCM inputs if passed
        if np.issubdtype(arr.dtype, np.integer):
            max_val = float(np.iinfo(arr.dtype).max)
            arr = arr.astype(np.float32) / max_val
        else:
            arr = arr.astype(np.float32)

        # Remove NaN/Inf and DC offset
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        if len(arr) > 0:
            arr = arr - float(np.mean(arr))

        if sample_rate != TARGET_SAMPLE_RATE and len(arr) > 0:
            arr = resample_audio(arr, sample_rate, TARGET_SAMPLE_RATE)

        arr = np.ascontiguousarray(arr, dtype=np.float32)
        rms = float(np.sqrt(np.mean(arr**2))) if len(arr) > 0 else 0.0
        peak = float(np.max(np.abs(arr))) if len(arr) > 0 else 0.0
        return arr, rms, peak

    async def transcribe_wake_phrase(self, audio_data: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> str:
        """Fast low-latency Whisper check (~0.25-0.35s on M3) for Stage-2 wake-phrase verification."""
        if audio_data is None or len(audio_data) == 0:
            return ""
        if not self._initialized or not self._model:
            return ""

        clean_audio, rms, peak = self._prepare_audio(audio_data, sample_rate=sample_rate)
        duration = len(clean_audio) / float(TARGET_SAMPLE_RATE)
        if duration < 0.30 or (rms < 0.008 and peak < 0.025):
            return ""

        try:
            loop = asyncio.get_running_loop()

            def _run_fast():
                with self._infer_lock:
                    if not self._initialized or self._model is None:
                        return ""
                    segs_iter, _ = self._model.transcribe(
                        clean_audio,
                        language="en",
                        beam_size=1,
                        best_of=1,
                        vad_filter=False,
                        condition_on_previous_text=False,
                        no_speech_threshold=0.55,
                        initial_prompt="Hey Jarvis",
                    )
                    parts = []
                    for seg in segs_iter:
                        if getattr(seg, "no_speech_prob", 0.0) <= 0.65:
                            txt = (seg.text or "").strip()
                            if txt:
                                parts.append(txt)
                    return " ".join(parts).strip()

            return await loop.run_in_executor(None, _run_fast)
        except Exception as e:
            logger.debug(f"Fast wake-phrase check skipped: {e}")
            return ""

    @handle_async_errors(
        default_return=TranscriptionResult(
            text="", language="", language_probability=0.0, duration=0.0, segments=[], error="Transcription failed"
        )
    )
    async def transcribe(
        self,
        audio_data: np.ndarray,
        sample_rate: int = TARGET_SAMPLE_RATE,
        audio_chunk: Optional[np.ndarray] = None,
    ) -> TranscriptionResult:
        """Transcribe 16kHz mono float32 audio data to text. Never fabricates text on silence."""
        if audio_data is None and audio_chunk is not None:
            audio_data = audio_chunk

        if audio_data is None or len(audio_data) == 0:
            return TranscriptionResult(
                text="",
                language="",
                language_probability=0.0,
                duration=0.0,
                segments=[],
                error="No audio captured",
            )

        clean_audio, rms, peak = self._prepare_audio(audio_data, sample_rate=sample_rate)
        duration = len(clean_audio) / float(TARGET_SAMPLE_RATE)

        if duration < self.MIN_AUDIO_SECONDS:
            return TranscriptionResult(
                text="",
                language="en",
                language_probability=0.0,
                duration=duration,
                segments=[],
                rms=rms,
                peak=peak,
                error="Recording too short",
            )

        # Honest silence / ambient-floor gate: never feed dead silence to Whisper
        if rms < self.MIN_RMS_THRESHOLD and peak < self.MIN_PEAK_THRESHOLD:
            logger.debug(f"Audio below speech threshold (rms={rms:.5f}, peak={peak:.5f})")
            return TranscriptionResult(
                text="",
                language="en",
                language_probability=0.0,
                duration=duration,
                segments=[],
                rms=rms,
                peak=peak,
                error="No speech detected (silence or very quiet input)",
            )

        if not self._initialized or not self._model:
            await self.initialize()

        try:
            loop = asyncio.get_running_loop()

            def _run_whisper():
                with self._infer_lock:
                    segs_iter, info = self._model.transcribe(
                        clean_audio,
                        language="en",
                        beam_size=5,
                        vad_filter=True,
                        vad_parameters=dict(min_silence_duration_ms=450, speech_pad_ms=250),
                        condition_on_previous_text=False,
                        no_speech_threshold=0.6,
                    )
                    return list(segs_iter), info

            segments, info = await loop.run_in_executor(None, _run_whisper)

            segment_list = []
            accepted_texts = []
            for segment in segments:
                no_speech_prob = getattr(segment, "no_speech_prob", 0.0)
                seg_text = (segment.text or "").strip()
                if not seg_text:
                    continue
                if no_speech_prob > 0.72:
                    logger.debug(f"Discarded low-confidence segment ({no_speech_prob:.2f}): {seg_text!r}")
                    continue
                segment_list.append(
                    {
                        "start": segment.start,
                        "end": segment.end,
                        "text": seg_text,
                        "no_speech_prob": no_speech_prob,
                    }
                )
                accepted_texts.append(seg_text)

            full_text = " ".join(accepted_texts).strip()

            # Reject common Whisper ambient hallucinations (single or repeated "thank you" loops)
            if full_text:
                low = full_text.lower()
                if low in _LOW_ENERGY_HALLUCINATIONS and peak < 0.06:
                    logger.debug(f"Filtered low-energy hallucination {full_text!r} (peak={peak:.4f})")
                    full_text = ""
                else:
                    # Catch repetitive Whisper silence loops like "Thank you very much. Thank you. Thank you."
                    cleaned_phrases = [
                        p.strip(" .!?,") for p in re.split(r"[.!?]+", low) if p.strip(" .!?,")
                    ]
                    if (
                        len(cleaned_phrases) >= 3
                        and all(
                            p in ("thank you", "thank you very much", "thanks", "thanks for watching", "you", "bye")
                            for p in cleaned_phrases
                        )
                    ):
                        logger.info(f"Filtered repetitive Whisper ambient hallucination: {full_text!r}")
                        full_text = ""

            return TranscriptionResult(
                text=full_text,
                language=getattr(info, "language", "en") or "en",
                language_probability=float(getattr(info, "language_probability", 0.0) or 0.0),
                duration=float(getattr(info, "duration", duration) or duration),
                segments=segment_list,
                rms=rms,
                peak=peak,
                error=None if full_text else "No clear speech recognized",
            )

        except Exception as e:
            self._last_error = str(e)
            logger.error(f"Transcription failed: {e}")
            raise VoiceError(f"Transcription failed: {e}")

    @handle_async_errors(
        default_return=TranscriptionResult(
            text="", language="", language_probability=0.0, duration=0.0, segments=[], error="File transcription failed"
        )
    )
    async def transcribe_file(self, file_path: str) -> TranscriptionResult:
        """Transcribe an audio file."""
        if not self._initialized or not self._model:
            await self.initialize()

        try:
            loop = asyncio.get_running_loop()

            def _run_file():
                segs_iter, info = self._model.transcribe(
                    file_path,
                    language="en",
                    beam_size=5,
                    vad_filter=True,
                    condition_on_previous_text=False,
                    no_speech_threshold=0.6,
                )
                return list(segs_iter), info

            segments, info = await loop.run_in_executor(None, _run_file)

            segment_list = []
            full_text_parts = []
            for segment in segments:
                seg_text = (segment.text or "").strip()
                if not seg_text:
                    continue
                segment_list.append(
                    {
                        "start": segment.start,
                        "end": segment.end,
                        "text": seg_text,
                    }
                )
                full_text_parts.append(seg_text)

            full_text = " ".join(full_text_parts).strip()
            return TranscriptionResult(
                text=full_text,
                language=getattr(info, "language", "en") or "en",
                language_probability=float(getattr(info, "language_probability", 0.0) or 0.0),
                duration=float(getattr(info, "duration", 0.0) or 0.0),
                segments=segment_list,
                error=None if full_text else "No speech detected in audio file",
            )

        except Exception as e:
            self._last_error = str(e)
            logger.error(f"File transcription failed: {e}")
            raise VoiceError(f"File transcription failed: {e}")

    def is_initialized(self) -> bool:
        """Check if model is initialized."""
        return self._initialized

    @property
    def last_error(self) -> Optional[str]:
        return self._last_error

    async def shutdown(self) -> None:
        """Shutdown and free resources."""
        self._model = None
        self._initialized = False
        logger.info("Speech to text shutdown")


# Global STT instance
_stt: SpeechToText | None = None


def get_speech_to_text() -> SpeechToText:
    """Get or create global STT instance."""
    global _stt
    if _stt is None:
        _stt = SpeechToText()
    return _stt
