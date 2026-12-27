"""Real Windows 11 hardware telemetry collector using Python stdlib only.

Zero extra dependencies (uses ctypes Win32 APIs and shutil.disk_usage).
Never fabricates readings — reports None cleanly if a metric is unavailable.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import sys
from ctypes import wintypes
from pathlib import Path

from rynis.core.models import SystemSnapshot


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


def _filetime_to_int(ft: _FILETIME) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


class SystemMonitor:
    """Collects genuine Windows 11 CPU, RAM, Disk, Battery, and Uptime metrics."""

    def __init__(self, disk_path: Path | None = None) -> None:
        self._is_windows = os.name == "nt"
        self._disk_path = disk_path or Path(os.environ.get("SystemDrive", "C:") + "\\")
        self._last_idle: int | None = None
        self._last_total: int | None = None

        release = platform.release()
        version = platform.version()
        if self._is_windows and version.startswith("10.0."):
            try:
                build = int(version.split(".")[2])
                os_name = "Windows 11" if build >= 22000 else f"Windows {release}"
                self._os_label = f"{os_name} (Build {build})"
            except (IndexError, ValueError):
                self._os_label = f"Windows {release} ({version})"
        else:
            self._os_label = f"{platform.system()} {release}"

        self._python_label = f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        self._hostname = platform.node() or "Local PC"

    def snapshot(self) -> SystemSnapshot:
        """Read current real OS metrics without blocking or fabricating values."""
        error_parts: list[str] = []
        cpu = self._read_cpu(error_parts)
        mem_pct, mem_used, mem_total = self._read_memory(error_parts)
        disk_pct, disk_free, disk_total = self._read_disk(error_parts)
        bat_pct, bat_plugged = self._read_battery()
        uptime = self._read_uptime()

        return SystemSnapshot(
            cpu_percent=cpu,
            memory_percent=mem_pct,
            memory_used_gb=mem_used,
            memory_total_gb=mem_total,
            disk_percent=disk_pct,
            disk_free_gb=disk_free,
            disk_total_gb=disk_total,
            battery_percent=bat_pct,
            battery_plugged=bat_plugged,
            uptime_seconds=uptime,
            os_label=self._os_label,
            python_label=self._python_label,
            hostname=self._hostname,
            error="; ".join(error_parts) if error_parts else None,
        )

    def _read_cpu(self, errors: list[str]) -> float | None:
        if not self._is_windows:
            return None
        try:
            idle = _FILETIME()
            kernel = _FILETIME()
            user = _FILETIME()
            ok = ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
            )
            if not ok:
                return None
            idle_val = _filetime_to_int(idle)
            total_val = _filetime_to_int(kernel) + _filetime_to_int(user)
            if self._last_idle is None or self._last_total is None:
                self._last_idle = idle_val
                self._last_total = total_val
                return 0.0
            delta_idle = idle_val - self._last_idle
            delta_total = total_val - self._last_total
            self._last_idle = idle_val
            self._last_total = total_val
            if delta_total <= 0:
                return None
            busy = max(0.0, min(100.0, (1.0 - (delta_idle / delta_total)) * 100.0))
            return round(busy, 1)
        except Exception as exc:
            errors.append(f"cpu:{exc.__class__.__name__}")
            return None

    def _read_memory(
        self, errors: list[str]
    ) -> tuple[float | None, float | None, float | None]:
        if not self._is_windows:
            return None, None, None
        try:
            status = _MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None, None, None
            total_gb = status.ullTotalPhys / (1024**3)
            avail_gb = status.ullAvailPhys / (1024**3)
            used_gb = max(0.0, total_gb - avail_gb)
            pct = float(status.dwMemoryLoad)
            return round(pct, 1), round(used_gb, 2), round(total_gb, 2)
        except Exception as exc:
            errors.append(f"memory:{exc.__class__.__name__}")
            return None, None, None

    def _read_disk(
        self, errors: list[str]
    ) -> tuple[float | None, float | None, float | None]:
        try:
            usage = shutil.disk_usage(self._disk_path)
            if usage.total <= 0:
                return None, None, None
            total_gb = usage.total / (1024**3)
            free_gb = usage.free / (1024**3)
            used_pct = ((usage.total - usage.free) / usage.total) * 100.0
            return round(used_pct, 1), round(free_gb, 1), round(total_gb, 1)
        except Exception as exc:
            errors.append(f"disk:{exc.__class__.__name__}")
            return None, None, None

    def _read_battery(self) -> tuple[float | None, bool | None]:
        if not self._is_windows:
            return None, None
        try:
            status = _SYSTEM_POWER_STATUS()
            if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
                return None, None
            if status.BatteryFlag == 128 or status.BatteryLifePercent == 255:
                return None, None
            plugged = status.ACLineStatus == 1 if status.ACLineStatus in (0, 1) else None
            return float(status.BatteryLifePercent), plugged
        except Exception:
            return None, None

    def _read_uptime(self) -> int | None:
        if not self._is_windows:
            return None
        try:
            get_tick = ctypes.windll.kernel32.GetTickCount64
            get_tick.restype = ctypes.c_uint64
            return int(get_tick() // 1000)
        except Exception:
            return None
