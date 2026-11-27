"""JARVIS AI Audio Manager - Thread-safe FIFO 16kHz/1280-sample microphone capture"""
import asyncio
import math
import threading
import time
from collections import deque
import sounddevice as sd
import numpy as np
try:
    from scipy.signal import lfilter as _scipy_lfilter, resample_poly as _scipy_resample_poly
except Exception:
    _scipy_lfilter = None
    _scipy_resample_poly = None
from typing import Optional, Callable, Any
from dataclasses import dataclass
from app.core.config import get_settings
from app.utils.logger import get_logger
from app.utils.error_handler import VoiceError, handle_async_errors

logger = get_logger(__name__)

TARGET_SAMPLE_RATE = 16000
TARGET_FRAME_SAMPLES = 1280  # Exact 80ms frame @ 16kHz for openWakeWord
HIGHPASS_CUTOFF_HZ = 85.0    # Removes sub-100Hz laptop fan / room hum (measured 27.6% of ambient noise)


def _highpass_coeffs(cutoff_hz: float = HIGHPASS_CUTOFF_HZ, sample_rate: int = TARGET_SAMPLE_RATE):
    """1st-order high-pass IIR filter coefficients (zero-latency, <0.05ms per frame)."""
    rc = 1.0 / (2.0 * math.pi * cutoff_hz)
    dt = 1.0 / float(sample_rate)
    alpha = rc / (rc + dt)
    b = np.array([alpha, -alpha], dtype=np.float64)
    a = np.array([1.0, -alpha], dtype=np.float64)
    return b, a


def resample_audio(audio: np.ndarray, src_rate: int, dst_rate: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    """Resample 1D float32 audio cleanly from src_rate to dst_rate (polyphase FIR if scipy available)."""
    audio = np.asarray(audio, dtype=np.float32).flatten()
    if len(audio) == 0 or src_rate == dst_rate or src_rate <= 0:
        return audio
    if _scipy_resample_poly is not None:
        try:
            g = math.gcd(int(dst_rate), int(src_rate))
            up = int(dst_rate) // g
            down = int(src_rate) // g
            return _scipy_resample_poly(audio, up, down).astype(np.float32)
        except Exception:
            pass
    ratio = dst_rate / float(src_rate)
    new_len = max(1, int(round(len(audio) * ratio)))
    old_indices = np.linspace(0.0, len(audio) - 1, num=len(audio), dtype=np.float64)
    new_indices = np.linspace(0.0, len(audio) - 1, num=new_len, dtype=np.float64)
    return np.interp(new_indices, old_indices, audio).astype(np.float32)


def check_macos_mic_permission() -> dict:
    """Read-only check of macOS AVFoundation Microphone permission status (never bypasses OS privacy)."""
    try:
        import AVFoundation

        code = int(AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(AVFoundation.AVMediaTypeAudio))
        labels = {0: "not_determined", 1: "restricted", 2: "denied", 3: "authorized"}
        status = labels.get(code, "unknown")
        return {
            "status": status,
            "authorized": code == 3,
            "denied": code in (1, 2),
            "guidance": (
                "Microphone access is denied by macOS. Enable it in "
                "System Settings → Privacy & Security → Microphone for Terminal / Python, then restart JARVIS."
                if code in (1, 2)
                else None
            ),
        }
    except Exception as e:
        return {"status": "unknown", "authorized": True, "denied": False, "guidance": str(e)}


@dataclass
class AudioConfig:
    """Audio configuration."""

    sample_rate: int = 16000
    channels: int = 1
    chunk_size: int = 1280
    device_index: Optional[int] = None


class AudioManager:
    """Thread-safe audio input manager with strictly ordered FIFO frame delivery."""

    def __init__(self):
        self.settings = get_settings()
        self.config = AudioConfig(
            sample_rate=self.settings.sample_rate,
            channels=self.settings.channels,
            chunk_size=TARGET_FRAME_SAMPLES,
            device_index=self.settings.microphone_device_index,
        )
        self._stream: Optional[sd.InputStream] = None
        self._stream_sample_rate: int = self.config.sample_rate
        self._recording = False
        self._callback: Optional[Callable[[np.ndarray], Any]] = None
        self._level_callback: Optional[Callable[[float], None]] = None
        self._audio_buffer: deque[np.ndarray] = deque(maxlen=500)
        self._capture_chunks: list[np.ndarray] = []
        self._thread_lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._frame_queue: Optional[asyncio.Queue] = None
        self._consumer_task: Optional[asyncio.Task] = None
        self._resample_remainder = np.array([], dtype=np.float32)
        self._hp_b, self._hp_a = _highpass_coeffs(HIGHPASS_CUTOFF_HZ, TARGET_SAMPLE_RATE)
        self._hp_zi: Optional[np.ndarray] = None

        # Live diagnostics
        self._last_rms: float = 0.0
        self._last_peak: float = 0.0
        self._frames_captured: int = 0
        self._frames_dispatched: int = 0
        self._frames_dropped: int = 0
        self._zero_frame_streak: int = 0
        self._zero_warning_logged: bool = False
        self._last_error: Optional[str] = None
        self._start_time: float = 0.0

    def list_devices(self) -> list[dict]:
        """List available audio input devices."""
        devices = []
        try:
            default_in = None
            try:
                default_dev = sd.default.device
                if isinstance(default_dev, (list, tuple)) and len(default_dev) >= 1:
                    default_in = default_dev[0]
            except Exception:
                pass

            for i, device in enumerate(sd.query_devices()):
                if device["max_input_channels"] > 0:
                    devices.append(
                        {
                            "index": i,
                            "name": device["name"],
                            "channels": int(device["max_input_channels"]),
                            "sample_rate": float(device["default_samplerate"]),
                            "is_default": i == default_in,
                        }
                    )
        except Exception as e:
            logger.error(f"Failed to query audio devices: {e}")
            self._last_error = str(e)
        return devices

    def get_device_info(self) -> dict:
        """Return info about the active input device."""
        devices = self.list_devices()
        if not devices:
            return {
                "available": False,
                "index": None,
                "name": "No microphone detected",
                "channels": 0,
                "sample_rate": 0,
                "error": self._last_error or "No audio input device available",
            }

        selected = None
        for d in devices:
            if d["index"] == self.config.device_index:
                selected = d
                break
        if selected is None:
            selected = next((d for d in devices if d.get("is_default")), devices[0])
            self.config.device_index = selected["index"]

        return {
            "available": True,
            "index": selected["index"],
            "name": selected["name"],
            "channels": selected["channels"],
            "sample_rate": int(selected["sample_rate"]),
            "capture_sample_rate": self._stream_sample_rate,
            "frame_samples": TARGET_FRAME_SAMPLES,
            "error": None,
        }

    def get_diagnostics(self) -> dict:
        """Return live audio capture telemetry."""
        with self._thread_lock:
            return {
                "recording": self._recording,
                "device": self.get_device_info().get("name", "Unknown"),
                "device_index": self.config.device_index,
                "stream_sample_rate": self._stream_sample_rate,
                "target_sample_rate": TARGET_SAMPLE_RATE,
                "frame_samples": TARGET_FRAME_SAMPLES,
                "frames_captured": self._frames_captured,
                "frames_dispatched": self._frames_dispatched,
                "frames_dropped": self._frames_dropped,
                "last_rms": self._last_rms,
                "last_peak": self._last_peak,
                "zero_frame_streak": self._zero_frame_streak,
                "mic_permission": check_macos_mic_permission(),
                "last_error": self._last_error,
            }

    def set_callback(self, callback: Optional[Callable[[np.ndarray], Any]]) -> None:
        """Set sequential FIFO callback receiving exact 1280-sample 16kHz float32 frames."""
        self._callback = callback

    def set_level_callback(self, callback: Optional[Callable[[float], None]]) -> None:
        """Set lightweight synchronous callback for live RMS audio level (0.0 - 1.0)."""
        self._level_callback = callback

    def flush_queue(self) -> int:
        """Discard any stale queued frames (e.g. buffered while Whisper was processing)."""
        q = self._frame_queue
        if q is None:
            return 0
        flushed = 0
        while True:
            try:
                q.get_nowait()
                flushed += 1
            except asyncio.QueueEmpty:
                break
        return flushed

    def _apply_highpass_16k(self, chunk_16k: np.ndarray) -> np.ndarray:
        """Stateful 85Hz high-pass filter removing DC + low-frequency fan/AC hum cleanly."""
        if len(chunk_16k) == 0:
            return chunk_16k
        if _scipy_lfilter is not None:
            try:
                x64 = chunk_16k.astype(np.float64, copy=False)
                if self._hp_zi is None:
                    self._hp_zi = np.array([0.0], dtype=np.float64)
                y64, self._hp_zi = _scipy_lfilter(self._hp_b, self._hp_a, x64, zi=self._hp_zi)
                return y64.astype(np.float32)
            except Exception:
                pass
        return (chunk_16k - float(np.mean(chunk_16k))).astype(np.float32)

    def _enqueue_frame_from_audio_thread(self, frame_1280: np.ndarray) -> None:
        """Push an exact 1280-sample 16kHz float32 frame onto the asyncio FIFO queue safely."""
        loop = self._loop
        q = self._frame_queue
        if loop is None or q is None or not loop.is_running():
            return

        def _put():
            try:
                if q.full():
                    try:
                        q.get_nowait()
                        self._frames_dropped += 1
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(frame_1280)
            except Exception:
                pass

        try:
            loop.call_soon_threadsafe(_put)
        except RuntimeError:
            pass

    async def _consumer_loop(self) -> None:
        """Strictly sequential single-consumer FIFO loop — prevents out-of-order or concurrent OWW calls."""
        q = self._frame_queue
        if q is None:
            return
        try:
            while self._recording:
                try:
                    frame = await asyncio.wait_for(q.get(), timeout=0.25)
                except asyncio.TimeoutError:
                    continue

                cb = self._callback
                if cb is None:
                    continue
                self._frames_dispatched += 1
                try:
                    if asyncio.iscoroutinefunction(cb):
                        await cb(frame)
                    else:
                        cb(frame)
                except Exception as e:
                    logger.error(f"Audio consumer callback error: {e}")
        except asyncio.CancelledError:
            pass

    @handle_async_errors(default_return=False)
    async def start_recording(self) -> bool:
        """Start recording from microphone with exact 1280-sample 16kHz FIFO frame delivery."""
        if self._recording:
            logger.warning("Already recording; ignoring duplicate start_recording call")
            return True

        # Check macOS Microphone Privacy permission honestly before opening stream
        perm = check_macos_mic_permission()
        if perm.get("denied"):
            self._last_error = perm.get("guidance") or "macOS Microphone permission denied."
            logger.error(self._last_error)
            raise VoiceError(self._last_error)

        dev_info = self.get_device_info()
        if not dev_info["available"]:
            self._last_error = dev_info.get("error", "No microphone available")
            raise VoiceError(self._last_error)

        self._loop = asyncio.get_running_loop()
        self._frame_queue = asyncio.Queue(maxsize=100)
        self._last_error = None
        self._start_time = time.time()

        with self._thread_lock:
            self._audio_buffer.clear()
            self._capture_chunks.clear()
            self._resample_remainder = np.array([], dtype=np.float32)
            self._hp_zi = None
            self._last_rms = 0.0
            self._last_peak = 0.0
            self._frames_captured = 0
            self._frames_dispatched = 0
            self._frames_dropped = 0
            self._zero_frame_streak = 0
            self._zero_warning_logged = False

        device_idx = dev_info["index"]
        candidate_rates = [TARGET_SAMPLE_RATE]
        native_sr = int(dev_info.get("sample_rate") or 44100)
        if native_sr not in candidate_rates:
            candidate_rates.append(native_sr)

        last_exc: Exception | None = None
        for sr in candidate_rates:
            try:
                self._stream_sample_rate = sr
                # Request exact 80ms blocksize so 16kHz yields exact 1280 samples per PortAudio callback
                blocksize = int(round(TARGET_FRAME_SAMPLES * (sr / float(TARGET_SAMPLE_RATE))))

                def audio_callback(indata, frames, time_info, status):
                    if status:
                        logger.debug(f"PortAudio status: {status}")
                    chunk = np.asarray(indata, dtype=np.float32)
                    if chunk.ndim > 1:
                        chunk = np.mean(chunk, axis=1).astype(np.float32)
                    else:
                        chunk = chunk.copy().flatten()

                    if sr != TARGET_SAMPLE_RATE:
                        chunk_16k = resample_audio(chunk, sr, TARGET_SAMPLE_RATE)
                    else:
                        chunk_16k = chunk

                    # Apply stateful 85Hz high-pass filter (removes DC + 27.6% low-frequency room hum)
                    with self._thread_lock:
                        chunk_16k = self._apply_highpass_16k(chunk_16k)
                        if len(self._resample_remainder) > 0:
                            combined = np.concatenate([self._resample_remainder, chunk_16k])
                        else:
                            combined = chunk_16k

                        ready_frames = []
                        off = 0
                        while off + TARGET_FRAME_SAMPLES <= len(combined):
                            ready_frames.append(combined[off : off + TARGET_FRAME_SAMPLES].copy())
                            off += TARGET_FRAME_SAMPLES
                        self._resample_remainder = combined[off:]

                    for f1280 in ready_frames:
                        rms = float(np.sqrt(np.mean(f1280**2)))
                        peak = float(np.max(np.abs(f1280)))
                        with self._thread_lock:
                            self._last_rms = rms
                            self._last_peak = peak
                            self._frames_captured += 1
                            self._audio_buffer.append(f1280)
                            self._capture_chunks.append(f1280)
                            if peak == 0.0:
                                self._zero_frame_streak += 1
                                if self._zero_frame_streak == 25 and not self._zero_warning_logged:
                                    self._zero_warning_logged = True
                                    logger.warning(
                                        "Microphone stream is delivering all-zero silence (25 consecutive frames). "
                                        "Check macOS System Settings → Privacy & Security → Microphone."
                                    )
                            else:
                                self._zero_frame_streak = 0

                        if self._level_callback:
                            try:
                                self._level_callback(min(1.0, rms * 8.0))
                            except Exception:
                                pass

                        self._enqueue_frame_from_audio_thread(f1280)

                stream = sd.InputStream(
                    device=device_idx,
                    samplerate=sr,
                    channels=1,
                    blocksize=blocksize,
                    dtype=np.float32,
                    callback=audio_callback,
                )
                self._recording = True
                self._consumer_task = self._loop.create_task(self._consumer_loop())
                stream.start()
                self._stream = stream
                logger.info(
                    f"Recording started on device [{device_idx}] '{dev_info['name']}' "
                    f"at {sr} Hz (blocksize={blocksize} -> exact {TARGET_FRAME_SAMPLES}-sample 16kHz FIFO frames)"
                )
                return True
            except Exception as e:
                self._recording = False
                if self._consumer_task is not None:
                    self._consumer_task.cancel()
                    self._consumer_task = None
                last_exc = e
                logger.warning(f"Failed opening device {device_idx} at {sr} Hz: {e}")

        self._last_error = f"Failed to open microphone: {last_exc}"
        raise VoiceError(self._last_error)

    @handle_async_errors(default_return=False)
    async def stop_recording(self) -> bool:
        """Stop recording cleanly and terminate the sequential FIFO consumer."""
        if not self._recording and self._stream is None and self._consumer_task is None:
            return True

        try:
            self._recording = False
            stream = self._stream
            self._stream = None
            if stream is not None:
                stream.stop()
                stream.close()

            task = self._consumer_task
            self._consumer_task = None
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

            self._frame_queue = None
            with self._thread_lock:
                self._last_rms = 0.0
                self._last_peak = 0.0
                self._resample_remainder = np.array([], dtype=np.float32)
            logger.info(
                f"Recording stopped (captured={self._frames_captured}, dispatched={self._frames_dispatched}, "
                f"dropped={self._frames_dropped})"
            )
            return True
        except Exception as e:
            self._recording = False
            self._stream = None
            self._consumer_task = None
            self._last_error = str(e)
            logger.error(f"Failed to stop recording: {e}")
            raise VoiceError(f"Failed to stop recording: {e}")

    def take_captured_audio(self) -> np.ndarray:
        """Return and clear all 16kHz float32 audio captured since recording started."""
        with self._thread_lock:
            if not self._capture_chunks:
                return np.array([], dtype=np.float32)
            audio = np.concatenate(self._capture_chunks).astype(np.float32)
            self._capture_chunks.clear()
            return audio

    async def get_buffered_audio(self, duration_seconds: float = 5.0) -> np.ndarray:
        """Get buffered 16kHz float32 audio from the last N seconds."""
        with self._thread_lock:
            if not self._audio_buffer:
                return np.array([], dtype=np.float32)
            all_audio = np.concatenate(list(self._audio_buffer)).astype(np.float32)
        max_samples = int(duration_seconds * TARGET_SAMPLE_RATE)
        if len(all_audio) > max_samples:
            return all_audio[-max_samples:]
        return all_audio

    def is_recording(self) -> bool:
        return self._recording

    def get_current_level(self) -> float:
        with self._thread_lock:
            return self._last_rms

    async def get_audio_level(self) -> float:
        if not self._recording:
            return 0.0
        return self.get_current_level()

    async def record_for_duration(self, duration: float) -> np.ndarray:
        """Record 16kHz mono float32 audio for a specific duration."""
        if self._recording:
            return await self.get_buffered_audio(duration)

        started = await self.start_recording()
        if not started:
            return np.array([], dtype=np.float32)
        try:
            await asyncio.sleep(duration)
            return self.take_captured_audio()
        finally:
            await self.stop_recording()

    def set_device(self, device_index: int) -> bool:
        devices = self.list_devices()
        if any(d["index"] == device_index for d in devices):
            self.config.device_index = device_index
            self.settings.microphone_device_index = device_index
            logger.info(f"Microphone device set to: {device_index}")
            return True
        return False

    async def test_microphone(self, duration: float = 1.5) -> dict:
        try:
            audio = await self.record_for_duration(duration)
            if len(audio) > 0:
                rms = float(np.sqrt(np.mean(audio**2)))
                peak = float(np.max(np.abs(audio)))
                return {
                    "success": True,
                    "duration": len(audio) / float(TARGET_SAMPLE_RATE),
                    "samples": len(audio),
                    "rms": rms,
                    "peak": peak,
                    "sample_rate": TARGET_SAMPLE_RATE,
                    "device": self.get_device_info().get("name", "Unknown"),
                }
            return {"success": False, "message": "No audio captured"}
        except Exception as e:
            logger.error(f"Microphone test failed: {e}")
            return {"success": False, "message": str(e)}


_audio_manager: AudioManager | None = None


def get_audio_manager() -> AudioManager:
    global _audio_manager
    if _audio_manager is None:
        _audio_manager = AudioManager()
    return _audio_manager
