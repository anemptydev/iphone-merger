from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

VIDEO_EXTENSIONS = {".mov", ".mp4", ".m4v"}
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
THUMB_CACHE_DIR = Path(tempfile.gettempdir()) / "iphone_lossless_merger_thumbs_v2"
THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def check_ffmpeg_tools() -> tuple[bool, str]:
    missing = [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]
    if missing:
        return False, f"Missing required tools in PATH: {', '.join(missing)}"
    return True, "OK"


@dataclass(frozen=True)
class SpecKey:
    """Technical signature required for safe zero-reencode stream copy."""
    v_codec: str
    coded_w: int
    coded_h: int
    rotation: int          # Normalized to 0, 90, 180, 270
    fps_bucket: int        # 0 = standard VFR (24-60fps), or exact bucket (30, 60, 120, 240)
    pix_fmt: str
    hdr: bool
    has_audio: bool
    a_codec: str
    a_channels: int
    a_sample_rate: int

    def for_grouping(self, strict_fps: bool) -> SpecKey:
        """Allow standard iPhone VFR (<=65fps) to merge unless strict_fps is enabled."""
        if strict_fps or self.fps_bucket > 65:
            return self
        return SpecKey(
            v_codec=self.v_codec,
            coded_w=self.coded_w,
            coded_h=self.coded_h,
            rotation=self.rotation,
            fps_bucket=0,
            pix_fmt=self.pix_fmt,
            hdr=self.hdr,
            has_audio=self.has_audio,
            a_codec=self.a_codec,
            a_channels=self.a_channels,
            a_sample_rate=self.a_sample_rate,
        )

    @property
    def resolution_label(self) -> str:
        long_side = max(self.coded_w, self.coded_h)
        if long_side >= 3800:
            return "4K"
        if long_side >= 2500:
            return "2.7K"
        if long_side >= 1900:
            return "1080p"
        if long_side >= 1200:
            return "720p"
        return f"{self.coded_w}x{self.coded_h}"

    @property
    def rotation_label(self) -> str:
        if self.rotation == 270:
            return "Rot 270° (-90°)"
        if self.rotation == 90:
            return "Rot 90° (+90°)"
        if self.rotation == 180:
            return "Rot 180° (Flipped)"
        return "Rot 0°"

    @property
    def mp4_compatible(self) -> bool:
        if self.v_codec.lower().startswith("prores"):
            return False
        if self.has_audio and self.a_codec.lower().startswith("pcm"):
            return False
        return True

    @property
    def target_ext(self) -> str:
        return "mp4" if self.mp4_compatible else "mov"

    def human_label(self, fps_override: Optional[str] = None) -> str:
        fps_str = fps_override or ("VFR" if self.fps_bucket == 0 else f"{self.fps_bucket}fps")
        parts = [
            f"{self.resolution_label} ({self.coded_w}x{self.coded_h})",
            fps_str,
            self.v_codec.upper(),
            "HDR" if self.hdr else "SDR",
            self.rotation_label,
        ]
        if self.has_audio:
            parts.append(f"{self.a_codec.upper()} {self.a_channels}ch {self.a_sample_rate // 1000}kHz")
        else:
            parts.append("No Audio")
        if not self.mp4_compatible:
            parts.append("MOV Only")
        return " · ".join(parts)

    @property
    def file_slug(self) -> str:
        fps_tag = "VFR" if self.fps_bucket == 0 else f"{self.fps_bucket}fps"
        hdr_tag = "HDR" if self.hdr else "SDR"
        audio_tag = f"{self.a_codec}{self.a_channels}ch" if self.has_audio else "noaudio"
        return f"{self.resolution_label}_{fps_tag}_{self.v_codec}_{hdr_tag}_r{self.rotation}_{audio_tag}"


@dataclass
class VideoClip:
    path: Path
    filename: str
    size_bytes: int
    duration: float
    creation_dt: datetime
    orientation: str       # "Landscape" or "Portrait"
    display_w: int
    display_h: int
    avg_fps: float
    spec: SpecKey
    original_day: str      # "YYYY-MM-DD"
    thumb_paths: list[Optional[Path]] = field(default_factory=lambda: [None, None, None])
    thumbs_loaded: bool = False


@dataclass
class SubGroup:
    orientation: str
    spec: SpecKey
    clips: list[VideoClip]
    included: bool = True

    @property
    def total_size(self) -> int:
        return sum(c.size_bytes for c in self.clips)

    @property
    def total_duration(self) -> float:
        return sum(c.duration for c in self.clips)

    @property
    def fps_summary(self) -> str:
        buckets = sorted({c.spec.fps_bucket for c in self.clips})
        if len(buckets) == 1:
            return f"{buckets[0]}fps"
        return f"{buckets[0]}–{buckets[-1]}fps VFR"

    @property
    def badge_label(self) -> str:
        return self.spec.human_label(fps_override=self.fps_summary)


@dataclass
class VideoGroup:
    group_id: str
    name: str
    is_misc: bool = False
    custom_name: bool = False
    included: bool = True
    clips: list[VideoClip] = field(default_factory=list)
    excluded_subgroups: set[tuple[str, SpecKey]] = field(default_factory=set)

    @property
    def display_name(self) -> str:
        if self.is_misc and not self.custom_name:
            if not self.clips:
                return "Misc"
            dates = sorted(c.creation_dt.strftime("%Y-%m-%d") for c in self.clips)
            if dates[0] == dates[-1]:
                return f"Misc_{dates[0]}"
            return f"Misc_{dates[0]}_to_{dates[-1]}"
        return self.name

    def get_subgroups(self, orientation: str, strict_fps: bool = False) -> list[SubGroup]:
        buckets: dict[SpecKey, list[VideoClip]] = {}
        for clip in self.clips:
            if clip.orientation == orientation:
                key = clip.spec.for_grouping(strict_fps)
                buckets.setdefault(key, []).append(clip)

        subgroups: list[SubGroup] = []
        for spec, items in buckets.items():
            items.sort(key=lambda c: (c.creation_dt, c.filename))
            is_inc = (orientation, spec) not in self.excluded_subgroups
            subgroups.append(SubGroup(orientation=orientation, spec=spec, clips=items, included=is_inc))

        # Largest clip count first (primary stream on top)
        subgroups.sort(key=lambda sg: (-len(sg.clips), sg.clips[0].creation_dt))
        return subgroups

    def count_by_orientation(self) -> tuple[int, int]:
        l_count = sum(1 for c in self.clips if c.orientation == "Landscape")
        p_count = sum(1 for c in self.clips if c.orientation == "Portrait")
        return l_count, p_count

    def total_size(self) -> int:
        return sum(c.size_bytes for c in self.clips)

    def has_mismatches(self, strict_fps: bool = False) -> bool:
        return (
            len(self.get_subgroups("Landscape", strict_fps)) > 1
            or len(self.get_subgroups("Portrait", strict_fps)) > 1
        )


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", name.strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned.strip("_") or "Group"


def format_size(num_bytes: int) -> str:
    val = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024 or unit == "TB":
            return f"{val:.2f} {unit}" if unit in ("GB", "TB") else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{num_bytes} B"


def format_duration(seconds: float) -> str:
    total = int(round(seconds))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def _parse_fps(stream: dict) -> tuple[float, int]:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = stream.get(key, "0/0")
        if "/" in raw:
            num_s, den_s = raw.split("/", 1)
            try:
                num, den = float(num_s), float(den_s)
                if den > 0 and num > 0:
                    fps = num / den
                    if fps <= 25.5:
                        return fps, 24
                    if fps <= 35.0:
                        return fps, 30
                    if fps <= 52.0:
                        return fps, 50
                    if fps <= 65.0:
                        return fps, 60
                    if fps <= 135.0:
                        return fps, 120
                    if fps <= 260.0:
                        return fps, 240
                    return fps, int(round(fps))
            except ValueError:
                pass
    return 30.0, 30


def _extract_rotation(stream: dict) -> int:
    # 1. Check displaymatrix side data (standard on modern iPhones)
    for side in stream.get("side_data_list", []):
        if "rotation" in side:
            try:
                return int(round(float(side["rotation"]))) % 360
            except (ValueError, TypeError):
                pass
    # 2. Fallback to legacy stream tags (sign convention is opposite of displaymatrix)
    tags = stream.get("tags", {})
    if "rotate" in tags:
        try:
            return (-int(round(float(tags["rotate"])))) % 360
        except (ValueError, TypeError):
            pass
    return 0


def _parse_creation_datetime(fmt: dict, path: Path) -> datetime:
    tags = {k.lower(): v for k, v in fmt.get("tags", {}).items()}

    apple_date = tags.get("com.apple.quicktime.creationdate")
    if apple_date:
        try:
            dt = datetime.fromisoformat(apple_date.replace("Z", "+00:00"))
            return dt.replace(tzinfo=None)
        except ValueError:
            pass

    utc_date = tags.get("creation_time")
    if utc_date:
        try:
            dt = datetime.fromisoformat(utc_date.replace("Z", "+00:00"))
            return dt.astimezone().replace(tzinfo=None)
        except ValueError:
            pass

    return datetime.fromtimestamp(path.stat().st_mtime)


def probe_video(path: Path) -> Optional[VideoClip]:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=NO_WINDOW,
        )
        if res.returncode != 0:
            return None
        data = json.loads(res.stdout)
    except Exception:
        return None

    streams = data.get("streams", [])
    fmt = data.get("format", {})

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v_stream:
        return None
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    coded_w = int(v_stream.get("width", 0))
    coded_h = int(v_stream.get("height", 0))
    if coded_w == 0 or coded_h == 0:
        return None

    rotation = _extract_rotation(v_stream)
    if rotation in (90, 270):
        disp_w, disp_h = coded_h, coded_w
    else:
        disp_w, disp_h = coded_w, coded_h

    orientation = "Portrait" if disp_h > disp_w else "Landscape"

    duration = 0.0
    for src in (fmt.get("duration"), v_stream.get("duration")):
        if src is not None:
            try:
                duration = float(src)
                break
            except ValueError:
                pass

    color_transfer = (v_stream.get("color_transfer") or "").lower()
    hdr = color_transfer in ("arib-std-b67", "smpte2084")
    avg_fps, fps_bucket = _parse_fps(v_stream)

    spec = SpecKey(
        v_codec=(v_stream.get("codec_name") or "unknown").lower(),
        coded_w=coded_w,
        coded_h=coded_h,
        rotation=rotation,
        fps_bucket=fps_bucket,
        pix_fmt=(v_stream.get("pix_fmt") or "unknown").lower(),
        hdr=hdr,
        has_audio=a_stream is not None,
        a_codec=(a_stream.get("codec_name") or "").lower() if a_stream else "",
        a_channels=int(a_stream.get("channels", 0)) if a_stream else 0,
        a_sample_rate=int(a_stream.get("sample_rate", 0)) if a_stream else 0,
    )

    creation_dt = _parse_creation_datetime(fmt, path)
    return VideoClip(
        path=path,
        filename=path.name,
        size_bytes=path.stat().st_size,
        duration=duration,
        creation_dt=creation_dt,
        orientation=orientation,
        display_w=disp_w,
        display_h=disp_h,
        avg_fps=avg_fps,
        spec=spec,
        original_day=creation_dt.strftime("%Y-%m-%d"),
    )


def scan_folder(
    folder: Path,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> list[VideoClip]:
    files = sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    )
    clips: list[VideoClip] = []
    total = len(files)
    for idx, fpath in enumerate(files, start=1):
        if progress_cb:
            progress_cb(idx, total, fpath.name)
        clip = probe_video(fpath)
        if clip:
            clips.append(clip)
    clips.sort(key=lambda c: (c.creation_dt, c.filename))
    return clips


def build_initial_groups(clips: list[VideoClip]) -> list[VideoGroup]:
    by_day: dict[str, list[VideoClip]] = {}
    for clip in clips:
        by_day.setdefault(clip.original_day, []).append(clip)

    groups: list[VideoGroup] = []
    for day in sorted(by_day.keys()):
        groups.append(VideoGroup(group_id=f"day_{day}", name=day, clips=by_day[day]))

    groups.append(VideoGroup(group_id="misc", name="Misc", is_misc=True, clips=[]))
    return groups


def generate_clip_thumbnails(clip: VideoClip) -> list[Optional[Path]]:
    """Extracts 3 PNG preview frames (15%, 50%, 85%), safe for 10-bit HDR HEVC."""
    stat = clip.path.stat()
    sig_raw = f"v2|{clip.path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}".encode("utf-8")
    sig = hashlib.sha1(sig_raw).hexdigest()[:16]

    fractions = (0.15, 0.50, 0.85)
    results: list[Optional[Path]] = []
    for idx, frac in enumerate(fractions):
        out_png = THUMB_CACHE_DIR / f"{sig}_{idx}.png"
        if out_png.exists() and out_png.stat().st_size > 0:
            results.append(out_png)
            continue

        seek_sec = max(0.0, clip.duration * frac) if clip.duration > 0.6 else 0.0
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{seek_sec:.3f}",
            "-i", str(clip.path),
            "-map", "0:v:0",
            "-frames:v", "1",
            "-vf", "scale=240:180:force_original_aspect_ratio=decrease,format=rgb24",
            str(out_png),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=20, creationflags=NO_WINDOW)
            results.append(out_png if res.returncode == 0 and out_png.exists() and out_png.stat().st_size > 0 else None)
        except Exception:
            results.append(None)

    clip.thumb_paths = results
    return results

def build_output_filename(
    group: VideoGroup,
    orientation: str,
    subgroup: SubGroup,
    total_subgroups_in_orientation: int,
    subgroup_index: int,
) -> str:
    base = sanitize_filename(group.display_name)
    ext = subgroup.spec.target_ext
    if total_subgroups_in_orientation <= 1:
        return f"{base}_{orientation}.{ext}"
    return f"{base}_{orientation}_part{subgroup_index + 1}_{subgroup.spec.file_slug}.{ext}"


def _escape_ffmeta(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\n", " ")
    )


def _probe_duration(path: Path) -> Optional[float]:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW)
        if res.returncode == 0:
            return float(res.stdout.strip())
    except Exception:
        pass
    return None


@dataclass
class ExportResult:
    output_path: Path
    clip_count: int
    expected_duration: float
    actual_duration: Optional[float]
    success: bool
    message: str


def export_subgroup(
    subgroup: SubGroup,
    output_path: Path,
) -> ExportResult:
    """Losslessly merges clips in a compatible subgroup with embedded chapter markers."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    expected_dur = subgroup.total_duration

    with tempfile.TemporaryDirectory(prefix="iphone_merge_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        list_file = tmp_path / "concat_list.txt"
        meta_file = tmp_path / "chapters.ffmeta"

        lines: list[str] = []
        for clip in subgroup.clips:
            posix_str = clip.path.resolve().as_posix().replace("'", "'\\''")
            lines.append(f"file '{posix_str}'")
        list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        earliest_iso = subgroup.clips[0].creation_dt.strftime("%Y-%m-%dT%H:%M:%S")
        meta_lines = [
            ";FFMETADATA1",
            f"creation_time={_escape_ffmeta(earliest_iso)}",
        ]
        cursor_ms = 0
        for clip in subgroup.clips:
            dur_ms = max(1, int(round(clip.duration * 1000)))
            end_ms = cursor_ms + dur_ms
            title = f"{clip.creation_dt.strftime('%Y-%m-%d %H:%M:%S')} - {clip.filename}"
            meta_lines.extend([
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={cursor_ms}",
                f"END={end_ms}",
                f"title={_escape_ffmeta(title)}",
            ])
            cursor_ms = end_ms
        meta_file.write_text("\n".join(meta_lines) + "\n", encoding="utf-8")

        cmd = [
            "ffmpeg",
            "-y",
            "-v", "error",
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_file),
            "-i", str(meta_file),
            "-map", "0:v:0",
            "-map", "0:a:0?",
            "-map_metadata", "1",
            "-map_chapters", "1",
            "-c", "copy",
        ]
        if subgroup.spec.v_codec == "hevc" and output_path.suffix.lower() == ".mp4":
            cmd.extend(["-tag:v", "hvc1"])
        cmd.extend(["-movflags", "+faststart", str(output_path)])

        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=NO_WINDOW,
        )

        if res.returncode != 0 or not output_path.exists():
            return ExportResult(
                output_path=output_path,
                clip_count=len(subgroup.clips),
                expected_duration=expected_dur,
                actual_duration=None,
                success=False,
                message=res.stderr.strip() or "FFmpeg failed during stream copy.",
            )

    actual_dur = _probe_duration(output_path)
    if actual_dur is None:
        return ExportResult(
            output_path=output_path,
            clip_count=len(subgroup.clips),
            expected_duration=expected_dur,
            actual_duration=None,
            success=True,
            message="Exported (could not verify duration).",
        )

    diff = abs(actual_dur - expected_dur)
    tolerance = max(1.5, 0.02 * expected_dur)
    status_msg = "Verified lossless" if diff <= tolerance else f"Duration diff: {diff:.1f}s (check playback)"
    return ExportResult(
        output_path=output_path,
        clip_count=len(subgroup.clips),
        expected_duration=expected_dur,
        actual_duration=actual_dur,
        success=True,
        message=status_msg,
    )