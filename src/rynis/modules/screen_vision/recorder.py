"""Advanced Real-Time Windows Desktop/Window/Region MP4 Video Recorder.

Supports real MP4 encoders in priority order (never creates fake videos):
1. `ffmpeg` on PATH (H.264 `yuv420p` + `faststart` — WhatsApp & Win11 ready)
2. `cv2` (`opencv-python` `mp4v` VideoWriter)
3. `imageio` + `imageio-ffmpeg` (H.264 MP4)

Also provides:
- Pause-excluded live timer
- Low disk-space guard
- Privacy auto-pause when sensitive/password windows focus
- Optional audio capture flags (graceful video-only fallback when no mic/audio)
- Full Recording Library (list, duration probe, rename, confirmed delete)
"""

from __future__ import annotations

import logging
import queue
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from rynis.modules.screen_vision.windows_inspector import get_active_window

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RecordingConfig:
    """User-selected capture configuration for one recording session."""

    capture_mode: str = "desktop"  # "desktop" | "window" | "region"
    monitor_index: int = 0
    window_hwnd: int = 0
    window_title: str = ""
    region: tuple[int, int, int, int] | None = None  # x, y, w, h (screen coords)
    resolution: str = "720p"  # "720p" | "1080p" | "original"
    fps: int = 15  # 15 | 30 | 60
    show_cursor: bool = True
    record_mic: bool = False
    record_system_audio: bool = False
    auto_record_tasks: bool = False


@dataclass(frozen=True)
class RecordingResult:
    ok: bool
    path: Path | None
    encoder: str
    frames_written: int
    duration_seconds: float
    size_bytes: int
    playable_verified: bool
    message: str


@dataclass(frozen=True)
class RecordingLibraryItem:
    path: Path
    name: str
    size_bytes: int
    created_at: str
    duration_seconds: float | None


def detect_video_encoder() -> tuple[str | None, str]:
    """Return `(encoder_key, human_description)` for available real MP4 encoder."""
    if shutil.which("ffmpeg"):
        return "ffmpeg", "FFmpeg (H.264 yuv420p MP4 — WhatsApp ready)"
    try:
        import cv2  # noqa: F401

        return "cv2", "OpenCV VideoWriter (mp4v MP4)"
    except Exception:
        pass
    try:
        import imageio  # noqa: F401
        import imageio_ffmpeg  # noqa: F401

        return "imageio", "imageio-ffmpeg (H.264 MP4)"
    except Exception:
        pass
    return (
        None,
        "No MP4 encoder found. Install 'ffmpeg' on PATH OR run "
        "'D:\\Rynis\\.venv\\Scripts\\pip.exe install imageio[ffmpeg]' (or opencv-python).",
    )


def compute_target_dimensions(src_w: int, src_h: int, resolution: str) -> tuple[int, int]:
    """Compute even width & height matching the chosen resolution preset."""
    sw = max(2, int(src_w))
    sh = max(2, int(src_h))
    res = resolution.strip().lower()
    if res == "720p":
        max_w, max_h = 1280.0, 720.0
    elif res == "1080p":
        max_w, max_h = 1920.0, 1080.0
    else:
        return (sw & ~1) or 2, (sh & ~1) or 2
    scale = min(1.0, max_w / float(sw), max_h / float(sh))
    out_w = max(2, int(round(sw * scale)) & ~1)
    out_h = max(2, int(round(sh * scale)) & ~1)
    return out_w, out_h


def check_disk_space_ok(directory: Path, *, min_free_mb: float = 250.0) -> tuple[bool, float, str]:
    """Ensure target recording drive has enough free space before recording."""
    try:
        probe = directory
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        usage = shutil.disk_usage(probe)
        free_mb = usage.free / (1024 * 1024)
        if free_mb < min_free_mb:
            return False, round(free_mb, 1), f"Low disk space ({free_mb:.0f} MB free). Free at least {min_free_mb:.0f} MB before recording."
        return True, round(free_mb, 1), f"{free_mb / 1024:.1f} GB free"
    except Exception as exc:
        return True, 0.0, f"Disk check unavailable: {exc}"


def verify_mp4_file(path: Path) -> tuple[bool, int, str]:
    """Verify an MP4 file exists, is non-empty, and has a valid `ftyp` header."""
    if not path.is_file():
        return False, 0, f"Recording file not found: {path}"
    size = path.stat().st_size
    if size < 4096:
        return False, size, f"Recording file too small ({size} bytes) — likely incomplete or corrupt."
    try:
        with path.open("rb") as f:
            header = f.read(16)
        if b"ftyp" not in header[:12]:
            return False, size, "File does not contain a valid MP4 'ftyp' container header."
    except Exception as exc:
        return False, size, f"Could not inspect MP4 header: {exc}"

    try:
        import cv2

        cap = cv2.VideoCapture(str(path))
        ok_read, _frame = cap.read()
        cap.release()
        if not ok_read:
            return False, size, "MP4 header valid, but OpenCV could not decode frame 0."
    except Exception:
        pass

    return True, size, f"Verified playable MP4 ({size / 1024:.1f} KB, valid MP4 header)."


def probe_mp4_duration_s(path: Path) -> float | None:
    """Return real duration in seconds using ffprobe or OpenCV when available."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [
                    ffprobe,
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return round(float(proc.stdout.strip()), 1)
        except Exception:
            pass
    try:
        import cv2

        cap = cv2.VideoCapture(str(path))
        fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
        cap.release()
        if fps > 0 and frames > 0:
            return round(frames / fps, 1)
    except Exception:
        pass
    return None


def list_recordings(directory: Path) -> list[RecordingLibraryItem]:
    """List all saved MP4 recordings inside `directory` sorted newest-first."""
    d = Path(directory)
    if not d.is_dir():
        return []
    files = sorted(
        (p for p in d.glob("*.mp4") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    items: list[RecordingLibraryItem] = []
    for p in files:
        st = p.stat()
        created = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        items.append(
            RecordingLibraryItem(
                path=p,
                name=p.name,
                size_bytes=st.st_size,
                created_at=created,
                duration_seconds=probe_mp4_duration_s(p),
            )
        )
    return items


def rename_recording(path: Path, new_name: str) -> tuple[bool, str, Path | None]:
    """Safely rename a recording inside the same folder (no overwrite, no traversal)."""
    src = Path(path)
    if not src.is_file():
        return False, "Recording file not found.", None
    cleaned = new_name.strip()
    if not cleaned or any(sep in cleaned for sep in ("/", "\\", "..")):
        return False, "Invalid filename (no slashes or '..').", None
    cleaned = re.sub(r'[<>:"|?*]', "_", cleaned)
    if not cleaned.lower().endswith(".mp4"):
        cleaned += ".mp4"
    dst = src.with_name(cleaned)
    if dst.exists():
        return False, f"A file named '{cleaned}' already exists.", None
    try:
        src.rename(dst)
        return True, f"Renamed to '{cleaned}'.", dst
    except Exception as exc:
        return False, f"Rename failed: {exc}", None


def delete_recording(path: Path, *, confirmed: bool = False) -> tuple[bool, str]:
    """Delete a recording ONLY when explicitly confirmed."""
    if not confirmed:
        return False, "Deletion blocked — explicit confirmation required."
    target = Path(path)
    if not target.is_file():
        return False, "Recording file not found."
    try:
        target.unlink()
        return True, f"Deleted recording '{target.name}'."
    except Exception as exc:
        return False, f"Could not delete '{target.name}': {exc}"


class ScreenRecorder:
    """Thread-safe push-frame MP4 recorder with pause-excluded timer & library helpers."""

    def __init__(self, output_dir: Path, fps: int = 15) -> None:
        self.output_dir = Path(output_dir)
        self.fps = max(2, min(60, int(fps)))
        self._lock = threading.RLock()
        self._recording = False
        self._paused = False
        self._privacy_paused = False
        self._encoder_key: str | None = None
        self._output_path: Path | None = None
        self._width = 0
        self._height = 0
        self._frames_written = 0
        self._start_time = 0.0
        self._pause_started = 0.0
        self._paused_total = 0.0
        self._queue: queue.Queue[bytes | None] = queue.Queue(maxsize=120)
        self._writer_thread: threading.Thread | None = None
        self._last_error = ""
        self._stop_event = threading.Event()
        self._ffmpeg_proc: subprocess.Popen | None = None

    def set_output_dir(self, path: Path) -> None:
        with self._lock:
            self.output_dir = Path(path)

    def set_fps(self, fps: int) -> None:
        with self._lock:
            self.fps = max(2, min(60, int(fps)))

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def is_privacy_paused(self) -> bool:
        with self._lock:
            return self._privacy_paused

    @property
    def output_path(self) -> Path | None:
        with self._lock:
            return self._output_path

    @property
    def frames_written(self) -> int:
        with self._lock:
            return self._frames_written

    @property
    def elapsed_seconds(self) -> float:
        """Real active recording duration (excludes paused time)."""
        with self._lock:
            if not self._recording:
                return 0.0
            now = time.monotonic()
            active_pause = (now - self._pause_started) if (self._paused or self._privacy_paused) else 0.0
            return max(0.0, (now - self._start_time) - self._paused_total - active_pause)

    def formatted_timer(self) -> str:
        secs = int(self.elapsed_seconds)
        mins, rem = divmod(secs, 60)
        hrs, mins = divmod(mins, 60)
        if hrs > 0:
            return f"{hrs:02d}:{mins:02d}:{rem:02d}"
        return f"{mins:02d}:{rem:02d}"

    def start(
        self,
        width: int,
        height: int,
        *,
        label: str = "rynis_rec",
        fps: int | None = None,
        audio_input: str | None = None,
    ) -> tuple[bool, str, Path | None]:
        """Start recording real RGB24 frames into an MP4 file."""
        with self._lock:
            if self._recording:
                return False, "A recording is already active.", self._output_path
            if fps is not None:
                self.fps = max(2, min(60, int(fps)))

        disk_ok, _free_mb, disk_msg = check_disk_space_ok(self.output_dir)
        if not disk_ok:
            return False, disk_msg, None

        enc_key, enc_desc = detect_video_encoder()
        if enc_key is None:
            return False, enc_desc, None

        even_w = max(2, int(width) & ~1)
        even_h = max(2, int(height) & ~1)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = self.output_dir / f"{label}_{stamp}.mp4"

        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

        with self._lock:
            self._encoder_key = enc_key
            self._output_path = out_path
            self._width = even_w
            self._height = even_h
            self._frames_written = 0
            self._last_error = ""
            self._paused = False
            self._privacy_paused = False
            self._start_time = time.monotonic()
            self._pause_started = 0.0
            self._paused_total = 0.0
            self._stop_event.clear()
            self._recording = True

        self._writer_thread = threading.Thread(
            target=self._writer_loop,
            args=(enc_key, out_path, even_w, even_h, audio_input),
            daemon=True,
            name="rynis-mp4-writer",
        )
        self._writer_thread.start()
        return True, f"Recording started ({enc_desc}, {even_w}x{even_h} @ {self.fps} FPS) -> {out_path.name}", out_path

    def push_rgb_frame(self, rgb_bytes: bytes) -> bool:
        """Push one raw RGB24 frame. Auto-pauses if a password/sensitive window focuses."""
        with self._lock:
            if not self._recording or self._paused:
                return False

        fg = get_active_window()
        if fg is not None and fg.is_sensitive:
            with self._lock:
                if not self._privacy_paused:
                    self._privacy_paused = True
                    self._pause_started = time.monotonic()
            return False
        with self._lock:
            if self._privacy_paused:
                self._paused_total += max(0.0, time.monotonic() - self._pause_started)
                self._pause_started = 0.0
                self._privacy_paused = False

        expected = self._width * self._height * 3
        if len(rgb_bytes) != expected:
            return False
        try:
            self._queue.put_nowait(rgb_bytes)
            return True
        except queue.Full:
            return False

    def pause(self) -> None:
        with self._lock:
            if self._recording and not self._paused:
                self._paused = True
                if not self._privacy_paused:
                    self._pause_started = time.monotonic()

    def resume(self) -> None:
        with self._lock:
            if self._recording and self._paused:
                if self._pause_started > 0:
                    self._paused_total += max(0.0, time.monotonic() - self._pause_started)
                    self._pause_started = 0.0
                self._paused = False
                self._privacy_paused = False

    def stop(self) -> RecordingResult:
        """Stop recording, flush MP4 container, and verify playability."""
        with self._lock:
            if not self._recording:
                return RecordingResult(False, None, "none", 0, 0.0, 0, False, "No active recording.")
            dur = self.elapsed_seconds
            self._recording = False
            self._stop_event.set()
            enc_key = self._encoder_key or "unknown"
            out_path = self._output_path

        try:
            self._queue.put(None, timeout=1.0)
        except queue.Full:
            pass

        if self._writer_thread is not None:
            self._writer_thread.join(timeout=10.0)

        frames = self._frames_written
        if self._last_error:
            return RecordingResult(False, out_path, enc_key, frames, dur, 0, False, f"Recording error: {self._last_error}")
        if out_path is None:
            return RecordingResult(False, None, enc_key, frames, dur, 0, False, "Missing output path.")
        if frames == 0:
            return RecordingResult(False, out_path, enc_key, 0, dur, 0, False, "No frames were captured.")

        playable, size_bytes, verify_msg = verify_mp4_file(out_path)
        return RecordingResult(
            ok=playable,
            path=out_path if out_path.is_file() else None,
            encoder=enc_key,
            frames_written=frames,
            duration_seconds=round(dur, 2),
            size_bytes=size_bytes,
            playable_verified=playable,
            message=f"{verify_msg} ({frames} frames, {dur:.1f}s)",
        )

    # ------------------------------------------------------------------
    # Encoder Loops
    # ------------------------------------------------------------------
    def _writer_loop(
        self,
        enc_key: str,
        out_path: Path,
        w: int,
        h: int,
        audio_input: str | None,
    ) -> None:
        try:
            if enc_key == "ffmpeg":
                self._encode_ffmpeg(out_path, w, h, audio_input)
            elif enc_key == "cv2":
                self._encode_cv2(out_path, w, h)
            elif enc_key == "imageio":
                self._encode_imageio(out_path, w, h)
        except Exception as exc:
            _logger.exception("Screen recording encoder failed")
            self._last_error = str(exc)

    def _encode_ffmpeg(self, out_path: Path, w: int, h: int, audio_input: str | None) -> None:
        cmd = [
            "ffmpeg",
            "-y",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-pix_fmt", "rgb24",
            "-s", f"{w}x{h}",
            "-r", str(self.fps),
            "-i", "-",
        ]
        if audio_input:
            cmd.extend(["-f", "dshow", "-i", f"audio={audio_input}", "-c:a", "aac", "-b:a", "128k", "-shortest"])
        else:
            cmd.append("-an")

        cmd.extend(
            [
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(out_path),
            ]
        )
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        self._ffmpeg_proc = proc
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                if proc.stdin is not None:
                    proc.stdin.write(item)
                with self._lock:
                    self._frames_written += 1
        finally:
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
                proc.wait(timeout=8.0)
            except Exception:
                proc.kill()
            if proc.returncode not in (0, None):
                err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
                self._last_error = f"ffmpeg exited {proc.returncode}: {err[-240:]}"

    def _encode_cv2(self, out_path: Path, w: int, h: int) -> None:
        import cv2
        import numpy as np

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(out_path), fourcc, float(self.fps), (w, h))
        if not writer.isOpened():
            raise RuntimeError("OpenCV VideoWriter failed to open MP4 output.")
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                arr = np.frombuffer(item, dtype=np.uint8).reshape((h, w, 3))
                bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
                writer.write(bgr)
                with self._lock:
                    self._frames_written += 1
        finally:
            writer.release()

    def _encode_imageio(self, out_path: Path, w: int, h: int) -> None:
        import imageio
        import numpy as np

        writer = imageio.get_writer(
            str(out_path),
            format="FFMPEG",
            fps=self.fps,
            codec="libx264",
            pixelformat="yuv420p",
        )
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                arr = np.frombuffer(item, dtype=np.uint8).reshape((h, w, 3))
                writer.append_data(arr)
                with self._lock:
                    self._frames_written += 1
        finally:
            writer.close()
