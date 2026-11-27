"""JARVIS AI System Monitor - Provides real system information"""
import asyncio
import platform
import psutil
import time
from datetime import datetime
from dataclasses import dataclass, asdict
from app.core.command_router import CommandResult
from app.utils.logger import get_logger
from app.utils.error_handler import handle_async_errors

logger = get_logger(__name__)


@dataclass
class SystemInfo:
    """System information snapshot."""

    cpu_percent: float
    cpu_count: int
    cpu_freq_current: float
    cpu_freq_max: float
    ram_total: int
    ram_used: int
    ram_percent: float
    ram_available: int
    disk_total: int
    disk_used: int
    disk_free: int
    disk_percent: float
    battery_percent: float | None
    battery_charging: bool | None
    battery_time_remaining: int | None
    uptime: int
    boot_time: float
    network_sent: int
    network_recv: int
    platform: str
    hostname: str


class SystemMonitor:
    """Monitors system resources and provides real system information."""

    def __init__(self):
        # Prime non-blocking CPU percent counter so subsequent interval=None calls are accurate
        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            pass
        try:
            self._last_net_io = psutil.net_io_counters()
        except Exception:
            self._last_net_io = None
        self._last_check = time.time()

    def _get_cpu_info(self, blocking: bool = False) -> dict:
        """Get CPU information."""
        freq = None
        try:
            freq = psutil.cpu_freq()
        except Exception:
            freq = None
        return {
            "percent": psutil.cpu_percent(interval=0.1 if blocking else None),
            "count": psutil.cpu_count(logical=True) or 0,
            "freq_current": freq.current if freq else 0,
            "freq_max": freq.max if freq else 0,
        }

    def _get_memory_info(self) -> dict:
        """Get memory information."""
        mem = psutil.virtual_memory()
        return {
            "total": mem.total,
            "used": mem.used,
            "percent": mem.percent,
            "available": mem.available,
        }

    def _get_disk_info(self) -> dict:
        """Get disk information."""
        disk = psutil.disk_usage("/")
        return {
            "total": disk.total,
            "used": disk.used,
            "free": disk.free,
            "percent": (disk.used / disk.total) * 100 if disk.total else 0.0,
        }

    def _get_battery_info(self) -> dict:
        """Get battery information."""
        try:
            battery = psutil.sensors_battery()
            if battery:
                return {
                    "percent": battery.percent,
                    "charging": battery.power_plugged,
                    "time_remaining": (
                        battery.secsleft
                        if battery.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN)
                        else None
                    ),
                }
        except Exception:
            pass
        return {"percent": None, "charging": None, "time_remaining": None}

    def _get_network_info(self) -> dict:
        """Get network information."""
        try:
            net_io = psutil.net_io_counters()
            return {
                "sent": net_io.bytes_sent,
                "recv": net_io.bytes_recv,
            }
        except Exception:
            return {"sent": 0, "recv": 0}

    def _get_uptime(self) -> int:
        """Get system uptime in seconds."""
        return int(time.time() - psutil.boot_time())

    def get_snapshot_fast(self) -> dict:
        """Non-blocking, low-CPU real system metrics snapshot for UI updates."""
        cpu = self._get_cpu_info(blocking=False)
        mem = self._get_memory_info()
        disk = self._get_disk_info()
        bat = self._get_battery_info()
        return {
            "cpu_percent": float(cpu["percent"]),
            "cpu_count": int(cpu["count"]),
            "ram_percent": float(mem["percent"]),
            "ram_used_gb": mem["used"] / (1024**3),
            "ram_total_gb": mem["total"] / (1024**3),
            "disk_percent": float(disk["percent"]),
            "disk_used_gb": disk["used"] / (1024**3),
            "disk_free_gb": disk["free"] / (1024**3),
            "disk_total_gb": disk["total"] / (1024**3),
            "battery_percent": bat["percent"],
            "battery_charging": bat["charging"],
            "uptime": self._get_uptime(),
        }

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to get system info"))
    async def get_system_info(self) -> CommandResult:
        """Get comprehensive system information."""
        loop = asyncio.get_running_loop()

        cpu_info = await loop.run_in_executor(None, self._get_cpu_info, True)
        mem_info = await loop.run_in_executor(None, self._get_memory_info)
        disk_info = await loop.run_in_executor(None, self._get_disk_info)
        battery_info = await loop.run_in_executor(None, self._get_battery_info)
        net_info = await loop.run_in_executor(None, self._get_network_info)

        info = SystemInfo(
            cpu_percent=cpu_info["percent"],
            cpu_count=cpu_info["count"],
            cpu_freq_current=cpu_info["freq_current"],
            cpu_freq_max=cpu_info["freq_max"],
            ram_total=mem_info["total"],
            ram_used=mem_info["used"],
            ram_percent=mem_info["percent"],
            ram_available=mem_info["available"],
            disk_total=disk_info["total"],
            disk_used=disk_info["used"],
            disk_free=disk_info["free"],
            disk_percent=disk_info["percent"],
            battery_percent=battery_info["percent"],
            battery_charging=battery_info["charging"],
            battery_time_remaining=battery_info["time_remaining"],
            uptime=self._get_uptime(),
            boot_time=psutil.boot_time(),
            network_sent=net_info["sent"],
            network_recv=net_info["recv"],
            platform=platform.platform(),
            hostname=platform.node(),
        )

        return CommandResult(
            success=True,
            message="System information retrieved",
            data=asdict(info),
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to get CPU info"))
    async def get_cpu_info(self) -> CommandResult:
        """Get CPU information."""
        loop = asyncio.get_running_loop()
        cpu_info = await loop.run_in_executor(None, self._get_cpu_info, True)
        return CommandResult(success=True, message="CPU info retrieved", data=cpu_info)

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to get memory info"))
    async def get_memory_info(self) -> CommandResult:
        """Get memory information."""
        loop = asyncio.get_running_loop()
        mem_info = await loop.run_in_executor(None, self._get_memory_info)
        mem_info["total_gb"] = round(mem_info["total"] / (1024**3), 2)
        mem_info["used_gb"] = round(mem_info["used"] / (1024**3), 2)
        mem_info["available_gb"] = round(mem_info["available"] / (1024**3), 2)
        return CommandResult(success=True, message="Memory info retrieved", data=mem_info)

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to get disk info"))
    async def get_disk_info(self) -> CommandResult:
        """Get disk information."""
        loop = asyncio.get_running_loop()
        disk_info = await loop.run_in_executor(None, self._get_disk_info)
        disk_info["total_gb"] = round(disk_info["total"] / (1024**3), 2)
        disk_info["used_gb"] = round(disk_info["used"] / (1024**3), 2)
        disk_info["free_gb"] = round(disk_info["free"] / (1024**3), 2)
        return CommandResult(success=True, message="Disk info retrieved", data=disk_info)

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to get battery info"))
    async def get_battery_info(self) -> CommandResult:
        """Get battery information."""
        loop = asyncio.get_running_loop()
        battery_info = await loop.run_in_executor(None, self._get_battery_info)
        return CommandResult(success=True, message="Battery info retrieved", data=battery_info)

    @handle_async_errors(default_return=CommandResult(success=False, message="Failed to get time"))
    async def get_time(self) -> CommandResult:
        """Get current date and time."""
        now = datetime.now()
        return CommandResult(
            success=True,
            message=f"Current time: {now.strftime('%I:%M %p')} ({now.strftime('%A, %B %d, %Y')})",
            data={
                "time": now.strftime("%H:%M:%S"),
                "date": now.strftime("%Y-%m-%d"),
                "day": now.strftime("%A"),
                "timezone": time.tzname[0],
                "timestamp": now.timestamp(),
            },
        )

    @handle_async_errors(default_return=CommandResult(success=False, message="Calculation failed"))
    async def calculate(self, expression: str) -> CommandResult:
        """Safely evaluate a mathematical expression."""
        allowed_chars = set("0123456789+-*/().% ")
        if not expression or not all(c in allowed_chars for c in expression):
            return CommandResult(
                success=False,
                message="Invalid expression. Only basic math operations allowed.",
            )

        try:
            result = eval(expression, {"__builtins__": {}}, {})
            return CommandResult(
                success=True,
                message=f"{expression} = {result}",
                data={"expression": expression, "result": result},
            )
        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Calculation error: {e}",
            )

    def format_bytes(self, bytes_val: int) -> str:
        """Format bytes to human readable string."""
        for unit in ["B", "KB", "MB", "GB", "TB"]:
            if bytes_val < 1024:
                return f"{bytes_val:.1f} {unit}"
            bytes_val /= 1024
        return f"{bytes_val:.1f} PB"

    def format_uptime(self, seconds: int) -> str:
        """Format uptime to human readable string."""
        days = seconds // 86400
        hours = (seconds % 86400) // 3600
        minutes = (seconds % 3600) // 60
        if days > 0:
            return f"{days}d {hours}h {minutes}m"
        elif hours > 0:
            return f"{hours}h {minutes}m"
        else:
            return f"{minutes}m"


# Global system monitor instance
_system_monitor: SystemMonitor | None = None


def get_system_monitor() -> SystemMonitor:
    """Get or create global system monitor instance."""
    global _system_monitor
    if _system_monitor is None:
        _system_monitor = SystemMonitor()
    return _system_monitor
