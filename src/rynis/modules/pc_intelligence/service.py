"""PC Intelligence Service for Windows 11 (zero extra dependencies).

Provides:
- Multi-drive storage discovery (`GetLogicalDrives` + `shutil.disk_usage`)
- Optional GPU telemetry via lazy `nvidia-smi` probe (graceful CPU-only fallback)
- Live running process enumeration (`CreateToolhelp32Snapshot`)
- Active visible application window list (reuses `screen_vision.windows_inspector`)
- Basic network identity & host specs (Intel i9 / 64GB aware, never crashes)
- System health score & honest resource advisories
"""

from __future__ import annotations

import ctypes
import os
import shutil
import socket
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

from rynis.core.models import SystemSnapshot
from rynis.modules.screen_vision.windows_inspector import list_visible_windows

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


@dataclass(frozen=True)
class DriveInfo:
    mount: str
    total_gb: float
    used_gb: float
    free_gb: float
    used_percent: float


@dataclass(frozen=True)
class GPUInfo:
    available: bool
    name: str
    utilization_percent: float | None = None
    memory_used_mb: float | None = None
    memory_total_mb: float | None = None
    temperature_c: float | None = None
    note: str = ""


@dataclass(frozen=True)
class ProcessEntry:
    pid: int
    name: str
    threads: int


@dataclass(frozen=True)
class NetworkInfo:
    hostname: str
    local_ip: str
    status: str


@dataclass(frozen=True)
class PCIntelligenceReport:
    snapshot: SystemSnapshot
    drives: list[DriveInfo] = field(default_factory=list)
    gpu: GPUInfo = field(default_factory=lambda: GPUInfo(False, "Not Detected", note="CPU mode"))
    network: NetworkInfo = field(default_factory=lambda: NetworkInfo("Local PC", "127.0.0.1", "Unknown"))
    process_count: int = 0
    top_processes: list[ProcessEntry] = field(default_factory=list)
    visible_apps: list[str] = field(default_factory=list)
    health_score: int = 100
    advisories: list[str] = field(default_factory=list)


class PCIntelligenceService:
    """Lazy, low-CPU hardware & process inspector tailored for Windows 11."""

    def __init__(self) -> None:
        self._is_windows = os.name == "nt"
        self._nvidia_smi_path: str | None = None
        self._gpu_probed = False
        self._last_gpu_poll = 0.0
        self._cached_gpu = GPUInfo(False, "No Dedicated GPU Detected", note="Running gracefully in CPU mode.")

    def list_drives(self) -> list[DriveInfo]:
        drives: list[DriveInfo] = []
        mounts: list[str] = []
        if self._is_windows:
            try:
                mask = ctypes.windll.kernel32.GetLogicalDrives()
                for i in range(26):
                    if mask & (1 << i):
                        mounts.append(f"{chr(65 + i)}:\\")
            except Exception:
                mounts = ["C:\\"]
        else:
            mounts = ["/"]

        for mount in mounts:
            try:
                usage = shutil.disk_usage(mount)
                if usage.total <= 0:
                    continue
                total_gb = usage.total / (1024**3)
                free_gb = usage.free / (1024**3)
                used_gb = max(0.0, total_gb - free_gb)
                pct = (used_gb / total_gb) * 100.0
                drives.append(
                    DriveInfo(
                        mount=mount,
                        total_gb=round(total_gb, 1),
                        used_gb=round(used_gb, 1),
                        free_gb=round(free_gb, 1),
                        used_percent=round(pct, 1),
                    )
                )
            except OSError:
                continue
        return drives

    def probe_gpu(self, *, force: bool = False) -> GPUInfo:
        """Lazily inspect NVIDIA GPU via `nvidia-smi` (cached; zero crash if absent)."""
        now = time.monotonic()
        if not self._gpu_probed:
            self._gpu_probed = True
            self._nvidia_smi_path = shutil.which("nvidia-smi")
        if not self._nvidia_smi_path:
            return self._cached_gpu
        if not force and (now - self._last_gpu_poll) < 8.0:
            return self._cached_gpu
        self._last_gpu_poll = now
        try:
            proc = subprocess.run(
                [
                    self._nvidia_smi_path,
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=2.5,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return self._cached_gpu
            parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
            if len(parts) < 5:
                return self._cached_gpu
            self._cached_gpu = GPUInfo(
                available=True,
                name=parts[0],
                utilization_percent=float(parts[1]),
                memory_used_mb=float(parts[2]),
                memory_total_mb=float(parts[3]),
                temperature_c=float(parts[4]),
                note="Live NVIDIA telemetry",
            )
        except Exception as exc:
            self._cached_gpu = GPUInfo(
                False,
                "GPU Probe Unavailable",
                note=f"Fallback CPU mode ({exc.__class__.__name__})",
            )
        return self._cached_gpu

    def list_processes(self, limit: int = 25) -> tuple[int, list[ProcessEntry]]:
        if not self._is_windows:
            return 0, []
        kernel32 = ctypes.windll.kernel32
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == INVALID_HANDLE_VALUE or snap == 0:
            return 0, []
        entries: list[ProcessEntry] = []
        try:
            pe = _PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(pe))
            while ok:
                entries.append(
                    ProcessEntry(
                        pid=int(pe.th32ProcessID),
                        name=str(pe.szExeFile),
                        threads=int(pe.cntThreads),
                    )
                )
                ok = kernel32.Process32NextW(snap, ctypes.byref(pe))
        except Exception:
            pass
        finally:
            kernel32.CloseHandle(snap)
        total = len(entries)
        entries.sort(key=lambda e: (-e.threads, e.name.lower()))
        return total, entries[:limit]

    @staticmethod
    def network_info() -> NetworkInfo:
        hostname = socket.gethostname() or "Local PC"
        local_ip = "127.0.0.1"
        status = "Offline / Loopback"
        try:
            addrs = socket.gethostbyname_ex(hostname)[2]
            non_loop = [a for a in addrs if not a.startswith("127.")]
            if non_loop:
                local_ip = non_loop[0]
                status = "LAN Connected"
        except Exception:
            pass
        return NetworkInfo(hostname=hostname, local_ip=local_ip, status=status)

    def build_report(self, snapshot: SystemSnapshot, *, include_processes: bool = True) -> PCIntelligenceReport:
        drives = self.list_drives()
        gpu = self.probe_gpu()
        net = self.network_info()
        proc_count, top_procs = self.list_processes(limit=25) if include_processes else (0, [])
        try:
            vis_apps = [f"{w.process_name}: {w.title[:48]}" for w in list_visible_windows()[:12]]
        except Exception:
            vis_apps = []

        score, advisories = self.evaluate_health(snapshot, drives, gpu)
        return PCIntelligenceReport(
            snapshot=snapshot,
            drives=drives,
            gpu=gpu,
            network=net,
            process_count=proc_count,
            top_processes=top_procs,
            visible_apps=vis_apps,
            health_score=score,
            advisories=advisories,
        )

    @staticmethod
    def evaluate_health(
        snapshot: SystemSnapshot,
        drives: list[DriveInfo] | None = None,
        gpu: GPUInfo | None = None,
    ) -> tuple[int, list[str]]:
        score = 100
        advisories: list[str] = []
        if snapshot.cpu_percent is not None:
            if snapshot.cpu_percent >= 92:
                score -= 22
                advisories.append(f"High CPU load ({snapshot.cpu_percent:.0f}%). Review busy apps in Process Monitor.")
            elif snapshot.cpu_percent >= 78:
                score -= 8
                advisories.append(f"Elevated CPU load ({snapshot.cpu_percent:.0f}%).")
        if snapshot.memory_percent is not None:
            if snapshot.memory_percent >= 90:
                score -= 25
                advisories.append(f"High RAM usage ({snapshot.memory_percent:.0f}%). Consider closing unused apps.")
            elif snapshot.memory_percent >= 80:
                score -= 10
                advisories.append(f"RAM usage is elevated ({snapshot.memory_percent:.0f}%).")
        for drv in drives or []:
            free_pct = 100.0 - drv.used_percent
            if free_pct <= 10.0 or drv.free_gb < 15.0:
                score -= 20
                advisories.append(f"Low disk space on {drv.mount} ({drv.free_gb:.1f} GB free, {drv.used_percent:.0f}% used).")
            elif free_pct <= 18.0:
                score -= 8
                advisories.append(f"Drive {drv.mount} is getting full ({drv.free_gb:.1f} GB free).")
        if gpu and gpu.available and gpu.temperature_c is not None and gpu.temperature_c >= 85:
            score -= 15
            advisories.append(f"GPU temperature high ({gpu.temperature_c:.0f} °C).")
        if not advisories:
            advisories.append("System health looks optimal — no resource warnings.")
        return max(0, min(100, score)), advisories
