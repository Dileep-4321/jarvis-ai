"""JARVIS AI Error Handling Utilities"""
import traceback
from functools import wraps
from typing import Callable, TypeVar, Any
from app.utils.logger import get_logger

logger = get_logger(__name__)

T = TypeVar("T")


class JarvisError(Exception):
    """Base exception for JARVIS AI."""

    def __init__(self, message: str, code: str | None = None, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__
        self.details = details or {}


class VoiceError(JarvisError):
    """Voice-related errors."""
    pass


class AIError(JarvisError):
    """AI model-related errors."""
    pass


class AutomationError(JarvisError):
    """Mac automation errors."""
    pass


class PermissionError(JarvisError):
    """Permission-related errors."""
    pass


class MemoryError(JarvisError):
    """Memory/database errors."""
    pass


def handle_errors(
    default_return: Any = None,
    log_errors: bool = True,
    reraise: bool = False,
    error_types: tuple[type[Exception], ...] = (Exception,),
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorator to handle errors gracefully."""

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            try:
                return func(*args, **kwargs)
            except error_types as e:
                if log_errors:
                    logger.error(
                        f"Error in {func.__name__}: {e}",
                        extra={"func": func.__name__, "error": str(e), "traceback": traceback.format_exc()},
                    )
                if reraise:
                    raise
                return default_return
            except Exception as e:
                if log_errors:
                    logger.critical(
                        f"Unexpected error in {func.__name__}: {e}",
                        extra={"func": func.__name__, "error": str(e), "traceback": traceback.format_exc()},
                    )
                if reraise:
                    raise
                return default_return

        return wrapper

    return decorator


def handle_async_errors(
    default_return: Any = None,
    log_errors: bool = True,
    reraise: bool = False,
    error_types: tuple[type[Exception], ...] = (Exception,),
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorator to handle async errors gracefully."""

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> T:
            try:
                return await func(*args, **kwargs)
            except error_types as e:
                if log_errors:
                    logger.error(
                        f"Error in {func.__name__}: {e}",
                        extra={"func": func.__name__, "error": str(e), "traceback": traceback.format_exc()},
                    )
                if reraise:
                    raise
                return default_return
            except Exception as e:
                if log_errors:
                    logger.critical(
                        f"Unexpected error in {func.__name__}: {e}",
                        extra={"func": func.__name__, "error": str(e), "traceback": traceback.format_exc()},
                    )
                if reraise:
                    raise
                return default_return

        return wrapper

    return decorator


def safe_execute(func: Callable[..., T], *args: Any, default: Any = None, **kwargs: Any) -> T:
    """Safely execute a function with error handling."""
    try:
        return func(*args, **kwargs)
    except Exception as e:
        logger.error(f"Safe execute failed for {func.__name__}: {e}")
        return default