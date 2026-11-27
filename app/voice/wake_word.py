"""JARVIS AI Wake Word Detection - Thread-safe, strictly ordered 'Hey JARVIS' openWakeWord detector"""
import asyncio
import os
import threading
import time
import numpy as np
from typing import Optional, Callable, Any
from dataclasses import dataclass
from app.core.config import get_settings
from app.utils.logger import get_logger
from app.utils.error_handler import VoiceError, handle_async_errors

logger = get_logger(__name__)

# openWakeWord processes exact 80ms frames (1280 samples @ 16kHz, int16)
OWW_FRAME_SAMPLES = 1280


@dataclass
class WakeWordResult:
    """Result of wake word detection."""

    detected: bool
    confidence: float
    model_name: str
    frames_processed: int = 0
    rms: float = 0.0
    peak: float = 0.0
    source: str = "openwakeword"
    transcript: str = ""


class WakeWordDetector:
    """Thread-safe local wake word detector using openWakeWord ('hey_jarvis_v0.1.onnx')."""

    COOLDOWN_SECONDS = 1.8

    def __init__(self):
        self.settings = get_settings()
        self._model = None
        self._initialized = False
        self._last_error: Optional[str] = None
        self._callback: Optional[Callable[[WakeWordResult], Any]] = None
        self._frame_callback: Optional[Callable[[dict], Any]] = None
        self._model_lock = threading.Lock()
        self._init_lock: Optional[asyncio.Lock] = None
        self._init_lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self._pcm_remainder = np.array([], dtype=np.int16)
        self._model_path: str = ""
        self._agc_gain: float = 1.0

        # Live diagnostic telemetry
        self._frames_processed: int = 0
        self._max_confidence: float = 0.0
        self._last_confidence: float = 0.0
        self._last_inference_ms: float = 0.0
        self._detections_count: int = 0
        self._last_detection_time: float = 0.0
        self._last_log_time: float = 0.0
        self._window_max_conf: float = 0.0
        self._window_max_rms: float = 0.0

    def has_local_models(self) -> bool:
        model_dir = os.path.expanduser("~/.openwakeword/models")
        required = ("hey_jarvis_v0.1.onnx", "melspectrogram.onnx", "embedding_model.onnx")
        return all(os.path.exists(os.path.join(model_dir, f)) for f in required)

    async def initialize(self) -> bool:
        """Initialize the wake word model using local ONNX files (idempotent, serialized, never recreated unnecessarily)."""
        if self._initialized and self._model is not None:
            return True
        loop = asyncio.get_running_loop()
        if self._init_lock is None or self._init_lock_loop is not loop:
            self._init_lock = asyncio.Lock()
            self._init_lock_loop = loop

        async with self._init_lock:
            if self._initialized and self._model is not None:
                return True
            try:
                from openwakeword.model import Model

                logger.info("Initializing wake word detector...")
                model_dir = os.path.expanduser("~/.openwakeword/models")

                hey_jarvis_onnx = os.path.join(model_dir, "hey_jarvis_v0.1.onnx")
                melspec_onnx = os.path.join(model_dir, "melspectrogram.onnx")
                embedding_onnx = os.path.join(model_dir, "embedding_model.onnx")

                if os.path.exists(hey_jarvis_onnx) and os.path.exists(melspec_onnx) and os.path.exists(embedding_onnx):
                    logger.info(f"Loading local openWakeWord ONNX models from {model_dir}")
                    model = await loop.run_in_executor(
                        None,
                        lambda: Model(
                            wakeword_models=[hey_jarvis_onnx],
                            inference_framework="onnx",
                            enable_speex_noise_suppression=False,
                            melspec_model_path=melspec_onnx,
                            embedding_model_path=embedding_onnx,
                        ),
                    )
                    with self._model_lock:
                        self._model = model
                        self._model_path = hey_jarvis_onnx
                        self._initialized = True
                        self._last_error = None
                        self._pcm_remainder = np.array([], dtype=np.int16)
                        self._last_log_time = time.time()
                    logger.info(
                        f"Wake word detector initialized: model={hey_jarvis_onnx} "
                        f"threshold={self.settings.wake_word_sensitivity:.2f}"
                    )
                    return True
                else:
                    self._last_error = f"Local wake word models not found in {model_dir}"
                    logger.warning(self._last_error)
                    return False

            except Exception as e:
                self._last_error = str(e)
                logger.error(f"Wake word initialization failed: {e}")
                raise VoiceError(f"Wake word initialization failed: {e}")

    def reset(self) -> None:
        """Reset openWakeWord internal ring buffers cleanly after a trigger or mode switch."""
        with self._model_lock:
            self._pcm_remainder = np.array([], dtype=np.int16)
            self._agc_gain = 1.0
            if self._model is not None and hasattr(self._model, "reset"):
                try:
                    self._model.reset()
                except Exception:
                    pass

    def set_callback(self, callback: Callable[[WakeWordResult], Any]) -> None:
        self._callback = callback

    def set_frame_callback(self, callback: Optional[Callable[[dict], Any]]) -> None:
        """Optional per-frame diagnostic hook receiving (frame, rms, peak, gain, conf, infer_ms)."""
        self._frame_callback = callback

    def _condition_speech_level(self, arr_f32: np.ndarray, rms: float, peak: float) -> tuple[np.ndarray, float]:
        """Gentle speech-only AGC keeping active voice near -20dBFS (rms~0.095) without amplifying room noise."""
        if rms > 0.025:
            desired = 0.095 / max(rms, 1e-6)
            desired = max(0.45, min(2.2, desired))
            if peak > 1e-6:
                desired = min(desired, 0.88 / peak)
            # Fast attack for loud speech, smooth lift for soft speech
            alpha = 0.55 if desired < self._agc_gain else 0.35
            self._agc_gain = (1.0 - alpha) * self._agc_gain + alpha * desired
        else:
            # Never boost background room noise: smoothly relax gain back to 1.0
            self._agc_gain = 0.85 * self._agc_gain + 0.15 * 1.0

        gain = self._agc_gain
        if abs(gain - 1.0) > 0.02:
            scaled = np.clip(arr_f32 * gain, -0.95, 0.95)
        else:
            scaled = np.clip(arr_f32, -1.0, 1.0)
        return scaled, gain

    def _predict_sync(self, audio_chunk: np.ndarray) -> tuple[float, str, int, float, float]:
        """Thread-safe synchronous 1280-sample int16 framing + speech-conditioned openWakeWord predict."""
        arr = np.asarray(audio_chunk).flatten()
        if len(arr) == 0:
            return 0.0, "", 0, 0.0, 0.0

        if np.issubdtype(arr.dtype, np.floating):
            arr_f32 = arr.astype(np.float32)
            rms = float(np.sqrt(np.mean(arr_f32**2)))
            peak = float(np.max(np.abs(arr_f32)))
        else:
            pcm16_in = arr.astype(np.int16)
            arr_f32 = pcm16_in.astype(np.float32) / 32768.0
            rms = float(np.sqrt(np.mean(arr_f32**2)))
            peak = float(np.max(np.abs(arr_f32)))

        with self._model_lock:
            if not self._initialized or self._model is None:
                return 0.0, "", 0, rms, peak

            conditioned, agc_gain = self._condition_speech_level(arr_f32, rms, peak)
            pcm16 = (conditioned * 32767.0).astype(np.int16)

            if len(self._pcm_remainder) > 0:
                buf = np.concatenate([self._pcm_remainder, pcm16])
            else:
                buf = pcm16

            best_conf = 0.0
            best_name = ""
            count = 0
            offset = 0
            infer_ms = 0.0
            while offset + OWW_FRAME_SAMPLES <= len(buf):
                frame = buf[offset : offset + OWW_FRAME_SAMPLES]
                offset += OWW_FRAME_SAMPLES
                t_inf = time.perf_counter()
                preds = self._model.predict(frame)
                infer_ms = (time.perf_counter() - t_inf) * 1000.0
                self._last_inference_ms = infer_ms
                count += 1
                self._frames_processed += 1
                frame_conf = 0.0
                for m_name, conf in preds.items():
                    val = float(conf)
                    if val > frame_conf:
                        frame_conf = val
                    if val > best_conf:
                        best_conf = val
                        best_name = m_name
                if self._frame_callback is not None:
                    try:
                        self._frame_callback(
                            {
                                "frame": self._frames_processed,
                                "rms": rms,
                                "peak": peak,
                                "agc_gain": agc_gain,
                                "confidence": frame_conf,
                                "infer_ms": infer_ms,
                                "model": best_name,
                            }
                        )
                    except Exception:
                        pass

            self._pcm_remainder = buf[offset:]
            self._last_confidence = best_conf
            if best_conf > self._max_confidence:
                self._max_confidence = best_conf
            if best_conf > self._window_max_conf:
                self._window_max_conf = best_conf
            if rms > self._window_max_rms:
                self._window_max_rms = rms

            # Periodic live diagnostic log (every ~5s while listening)
            now = time.time()
            if count > 0 and (now - self._last_log_time) >= 5.0:
                logger.info(
                    f"[WakeWord Telemetry] frames={self._frames_processed} "
                    f"window_max_rms={self._window_max_rms:.4f} "
                    f"window_max_conf={self._window_max_conf:.4f} "
                    f"threshold={self.settings.wake_word_sensitivity:.2f} "
                    f"infer_ms={self._last_inference_ms:.2f}"
                )
                self._last_log_time = now
                self._window_max_conf = 0.0
                self._window_max_rms = 0.0

            return best_conf, best_name, count, rms, peak

    @handle_async_errors(default_return=WakeWordResult(detected=False, confidence=0.0, model_name=""))
    async def process_audio(self, audio_chunk: np.ndarray) -> WakeWordResult:
        """Process 16kHz audio in strictly locked 1280-sample int16 frames."""
        if not self._initialized or not self._model:
            return WakeWordResult(detected=False, confidence=0.0, model_name="")

        try:
            loop = asyncio.get_running_loop()
            best_confidence, best_model, count, rms, peak = await loop.run_in_executor(
                None, self._predict_sync, audio_chunk
            )

            now = time.time()
            in_cooldown = (now - self._last_detection_time) < self.COOLDOWN_SECONDS
            threshold = float(self.settings.wake_word_sensitivity)
            detected = (count > 0) and (best_confidence >= threshold) and (not in_cooldown)

            result = WakeWordResult(
                detected=detected,
                confidence=best_confidence,
                model_name=best_model,
                frames_processed=self._frames_processed,
                rms=rms,
                peak=peak,
            )

            if detected:
                self._last_detection_time = now
                self._detections_count += 1
                self.reset()
                logger.info(
                    f"[WakeWord DETECTED #{self._detections_count}] model={best_model} "
                    f"confidence={best_confidence:.4f} (threshold={threshold:.2f}) "
                    f"rms={rms:.4f} peak={peak:.4f} frames={self._frames_processed}"
                )
                if self._callback:
                    if asyncio.iscoroutinefunction(self._callback):
                        await self._callback(result)
                    else:
                        self._callback(result)

            return result

        except Exception as e:
            logger.error(f"Wake word processing failed: {e}")
            return WakeWordResult(detected=False, confidence=0.0, model_name="")

    def get_diagnostics(self) -> dict:
        return {
            "initialized": self._initialized,
            "model_path": self._model_path,
            "threshold": float(self.settings.wake_word_sensitivity),
            "frames_processed": self._frames_processed,
            "last_confidence": self._last_confidence,
            "max_confidence": self._max_confidence,
            "detections_count": self._detections_count,
            "last_error": self._last_error,
        }

    def get_available_models(self) -> list[str]:
        try:
            import openwakeword.utils
            return openwakeword.utils.get_model_names()
        except Exception:
            return ["hey_jarvis"]

    def is_initialized(self) -> bool:
        return self._initialized

    @property
    def last_error(self) -> Optional[str]:
        return self._last_error

    async def shutdown(self) -> None:
        with self._model_lock:
            self._model = None
            self._initialized = False
            self._pcm_remainder = np.array([], dtype=np.int16)
        logger.info("Wake word detector shutdown")


_wake_word: WakeWordDetector | None = None


def get_wake_word_detector() -> WakeWordDetector:
    global _wake_word
    if _wake_word is None:
        _wake_word = WakeWordDetector()
    return _wake_word
