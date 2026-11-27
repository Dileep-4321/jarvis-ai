"""JARVIS AI Async Bridge - Runs a single persistent asyncio event loop on a background thread"""
import asyncio
import threading
from concurrent.futures import Future
from typing import Any, Callable, Coroutine, Optional
from PySide6.QtCore import QObject, Signal
from app.utils.logger import get_logger

logger = get_logger(__name__)


class AsyncBridge(QObject):
    """Thread-safe bridge between Qt main thread and a single persistent asyncio event loop."""

    _deliver_result = Signal(object, object)
    _deliver_error = Signal(object, object)
    _deliver_callback = Signal(object, object)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._stopped = False

        self._deliver_result.connect(self._on_deliver_result)
        self._deliver_error.connect(self._on_deliver_error)
        self._deliver_callback.connect(self._on_deliver_callback)
        self.start()

    def start(self) -> None:
        """Start the dedicated asyncio worker thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stopped = False
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, name="JarvisAsyncLoop", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception as e:
                logger.debug(f"Async loop cleanup note: {e}")
            finally:
                loop.close()

    @property
    def loop(self) -> Optional[asyncio.AbstractEventLoop]:
        return self._loop

    def call_on_ui(self, callback: Callable[[Any], None], payload: Any = None) -> None:
        """Safely invoke a callback on the Qt GUI main thread from any thread."""
        if not self._stopped:
            self._deliver_callback.emit(callback, payload)

    def submit(
        self,
        coro: Coroutine[Any, Any, Any],
        on_done: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[Exception], None]] = None,
    ) -> Optional[Future]:
        """Submit an async coroutine to run on the persistent background event loop."""
        if self._stopped or self._loop is None or not self._loop.is_running():
            coro.close()
            if on_error:
                self._deliver_error.emit(on_error, RuntimeError("Async worker loop is not running"))
            return None

        future = asyncio.run_coroutine_threadsafe(coro, self._loop)

        def _done_cb(fut: Future) -> None:
            if self._stopped:
                return
            try:
                result = fut.result()
                if on_done:
                    self._deliver_result.emit(on_done, result)
            except Exception as exc:
                if on_error:
                    self._deliver_error.emit(on_error, exc)
                else:
                    logger.error(f"Unhandled async task error: {exc}")

        future.add_done_callback(_done_cb)
        return future

    def run_sync(self, coro: Coroutine[Any, Any, Any], timeout: float = 10.0) -> Any:
        """Synchronously wait for a coroutine (primarily for clean shutdown)."""
        if self._loop is None or not self._loop.is_running():
            coro.close()
            return None
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def stop(self) -> None:
        """Gracefully stop the background asyncio loop."""
        if self._stopped:
            return
        self._stopped = True
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _on_deliver_result(self, callback: Callable[[Any], None], result: Any) -> None:
        if not self._stopped and callback:
            callback(result)

    def _on_deliver_error(self, callback: Callable[[Exception], None], exc: Exception) -> None:
        if not self._stopped and callback:
            callback(exc)

    def _on_deliver_callback(self, callback: Callable[[Any], None], payload: Any) -> None:
        if not self._stopped and callback:
            callback(payload)
