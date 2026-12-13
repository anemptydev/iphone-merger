from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

VIDEO_EXTENSIONS = {".mov", ".mp4", ".m4v"}
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
THUMB_CACHE_DIR = Path(tempfile.gettempdir()) / "iphone_lossless_merger_thumbs_v2"
THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)

MONTH_NAMES = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

GROUPING_MODES: list[tuple[str, str]] = [
    ("smart_month", "Smart Month (< N/day)"),
    ("by_day", "By Day"),
    ("smart_week", "Smart Week (< N/day)"),
    ("quiet_stretch", "Quiet Stretch (< N/day)"),
]

_DJI_FILENAME_RE = re.compile(
    r"(?i)(?:^|[^A-Za-z0-9])DJI_(\d{4})(\d{2})(\d{2})_?(\d{2})(\d{2})(\d{2})(?!\d)"
)
_SRT_DT_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})")
_DJI_TAG_KEYS = {"encoder", "make", "com.apple.quicktime.make", "handler_name"}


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
    camera_source: str = "Other"
    date_source: str = "Metadata"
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


def _normalize_path_key(path: Path) -> str:
    """Normalizes a path (resolved & case-normalized) for reliable deduplication."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = Path(os.path.abspath(str(path)))
    return os.path.normcase(str(resolved))


def _collect_tags(fmt: dict, streams: list[dict]) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Collects lowercased metadata tags from streams and format (format takes precedence)."""
    pairs: list[tuple[str, str]] = []
    merged: dict[str, str] = {}
    for s in streams:
        for k, v in (s.get("tags") or {}).items():
            kl, vl = str(k).lower(), str(v)
            pairs.append((kl, vl))
            merged[kl] = vl
    for k, v in (fmt.get("tags") or {}).items():
        kl, vl = str(k).lower(), str(v)
        pairs.append((kl, vl))
        merged[kl] = vl
    return merged, pairs


def _detect_camera_source(path: Path, tag_pairs: list[tuple[str, str]]) -> str:
    """Identifies whether a clip originated from DJI, iPhone, or Other."""
    if path.name.lower().startswith("dji"):
        return "DJI"
    for k, v in tag_pairs:
        if k in _DJI_TAG_KEYS and "dji" in v.lower():
            return "DJI"
    for k, v in tag_pairs:
        vl = v.lower()
        if k == "com.apple.quicktime.creationdate" or "apple" in k or "apple" in vl or "iphone" in k or "iphone" in vl:
            return "iPhone"
    return "Other"


def _parse_dji_filename_datetime(stem: str) -> Optional[datetime]:
    """Extracts a validated calendar timestamp from DJI filename conventions."""
    match = _DJI_FILENAME_RE.search(stem)
    if not match:
        return None
    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    if not (2000 <= year <= 2100):
        return None
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def _parse_dji_srt_datetime(path: Path) -> Optional[datetime]:
    """Parses the first valid YYYY-MM-DD HH:MM:SS timestamp from a matching .SRT sidecar."""
    seen: set[str] = set()
    for ext in (".SRT", ".srt"):
        srt_path = path.with_suffix(ext)
        key = _normalize_path_key(srt_path)
        if key in seen:
            continue
        seen.add(key)
        if not srt_path.is_file():
            continue
        try:
            with srt_path.open("r", encoding="utf-8", errors="replace") as fh:
                chunk = fh.read(65536)
        except OSError:
            continue
        for match in _SRT_DT_RE.finditer(chunk):
            year, month, day, hour, minute, second = (int(part) for part in match.groups())
            if not (2000 <= year <= 2100):
                continue
            try:
                return datetime(year, month, day, hour, minute, second)
            except ValueError:
                continue
    return None


def _parse_creation_datetime(
    merged_tags: dict[str, str],
    path: Path,
    camera_source: str,
) -> tuple[datetime, str]:
    """Deterministic timestamp extraction waterfall returning (local_naive_dt, date_source)."""
    # 1. Apple QuickTime Local Date
    apple_date = merged_tags.get("com.apple.quicktime.creationdate")
    if apple_date:
        try:
            dt = datetime.fromisoformat(apple_date.strip().replace("Z", "+00:00"))
            return dt.replace(tzinfo=None), "QuickTime"
        except ValueError:
            pass

    # 2. DJI Filename Timestamp
    dji_fn_dt = _parse_dji_filename_datetime(path.stem)
    if dji_fn_dt is not None:
        return dji_fn_dt, "DJI Filename"

    # 3. DJI .SRT Sidecar Fallback
    if camera_source == "DJI":
        srt_dt = _parse_dji_srt_datetime(path)
        if srt_dt is not None:
            return srt_dt, "DJI SRT"

    # 4. Container creation_time
    utc_date = merged_tags.get("creation_time")
    if utc_date:
        try:
            dt = datetime.fromisoformat(utc_date.strip().replace("Z", "+00:00"))
            if dt.year >= 1990:
                if camera_source == "DJI":
                    return dt.replace(tzinfo=None), "DJI Meta"
                return dt.astimezone().replace(tzinfo=None), "Metadata"
        except ValueError:
            pass

    # 5. Filesystem Fallback
    return datetime.fromtimestamp(path.stat().st_mtime), "File mtime ⚠"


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

    merged_tags, tag_pairs = _collect_tags(fmt, streams)
    camera_source = _detect_camera_source(path, tag_pairs)
    creation_dt, date_source = _parse_creation_datetime(merged_tags, path, camera_source)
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
        camera_source=camera_source,
        date_source=date_source,
    )


def scan_folder(
    folder: Path,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    existing_paths: Optional[Iterable[Path | str]] = None,
) -> list[VideoClip]:
    """Recursively scans folder for video files, skipping macOS ._ junk and duplicates."""
    seen: set[str] = {_normalize_path_key(Path(p)) for p in (existing_paths or ())}
    files: list[Path] = []
    for p in folder.rglob("*"):
        if not p.is_file():
            continue
        if p.name.startswith("._"):
            continue
        if p.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        key = _normalize_path_key(p)
        if key in seen:
            continue
        seen.add(key)
        files.append(p)

    files.sort(key=lambda p: str(p).lower())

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


def _normalize_grouping_mode(mode: str) -> str:
    m = mode.strip().lower()
    if m in ("smart_month", "smart month", "smart month (< n/day)"):
        return "smart_month"
    if m in ("by_day", "by day"):
        return "by_day"
    if m in ("smart_week", "smart week", "smart week (< n/day)"):
        return "smart_week"
    if m in ("quiet_stretch", "quiet stretch", "quiet stretch (< n/day)"):
        return "quiet_stretch"
    return "smart_month"


def build_groups(
    clips: list[VideoClip],
    mode: str = "smart_month",
    min_clips_per_day: int = 5,
) -> list[VideoGroup]:
    """Groups clips chronologically according to the selected grouping mode and threshold."""
    norm_mode = _normalize_grouping_mode(mode)
    threshold = max(2, int(min_clips_per_day))

    by_day: dict[str, list[VideoClip]] = {}
    for clip in clips:
        by_day.setdefault(clip.original_day, []).append(clip)
    for items in by_day.values():
        items.sort(key=lambda c: (c.creation_dt, c.filename))

    sorted_days = sorted(by_day.keys())
    groups: list[VideoGroup] = []

    if norm_mode == "by_day":
        for day in sorted_days:
            groups.append(VideoGroup(group_id=f"day_{day}", name=day, clips=list(by_day[day])))

    elif norm_mode == "smart_month":
        monthly_misc: dict[str, list[VideoClip]] = {}
        for day in sorted_days:
            day_clips = by_day[day]
            if len(day_clips) >= threshold:
                groups.append(VideoGroup(group_id=f"day_{day}", name=day, clips=list(day_clips)))
            else:
                ym = day[:7]
                monthly_misc.setdefault(ym, []).extend(day_clips)

        for ym, m_clips in sorted(monthly_misc.items()):
            m_clips.sort(key=lambda c: (c.creation_dt, c.filename))
            year_s, month_s = ym.split("-", 1)
            month_name = MONTH_NAMES[int(month_s)]
            groups.append(
                VideoGroup(
                    group_id=f"month_misc_{ym}",
                    name=f"{month_name}_{year_s}_Misc",
                    clips=m_clips,
                )
            )

    elif norm_mode == "smart_week":
        weekly_misc: dict[tuple[int, int], list[VideoClip]] = {}
        for day in sorted_days:
            day_clips = by_day[day]
            if len(day_clips) >= threshold:
                groups.append(VideoGroup(group_id=f"day_{day}", name=day, clips=list(day_clips)))
            else:
                iso_year, iso_week, _ = date.fromisoformat(day).isocalendar()
                weekly_misc.setdefault((iso_year, iso_week), []).extend(day_clips)

        for (iso_year, iso_week), w_clips in sorted(weekly_misc.items()):
            w_clips.sort(key=lambda c: (c.creation_dt, c.filename))
            dates = sorted({c.original_day for c in w_clips})
            w_name = f"Week_{dates[0]}" if dates[0] == dates[-1] else f"Week_{dates[0]}_to_{dates[-1]}"
            groups.append(
                VideoGroup(
                    group_id=f"week_{iso_year}_w{iso_week:02d}",
                    name=w_name,
                    clips=w_clips,
                )
            )

    elif norm_mode == "quiet_stretch":
        stretch_days: list[str] = []
        stretch_clips: list[VideoClip] = []
        stretch_start: Optional[date] = None

        def flush_stretch() -> None:
            nonlocal stretch_days, stretch_clips, stretch_start
            if not stretch_clips:
                return
            stretch_clips.sort(key=lambda c: (c.creation_dt, c.filename))
            first_d = stretch_days[0]
            last_d = stretch_days[-1]
            s_name = first_d if first_d == last_d else f"{first_d}_to_{last_d}"
            groups.append(
                VideoGroup(
                    group_id=f"stretch_{first_d}_{last_d}",
                    name=s_name,
                    clips=list(stretch_clips),
                )
            )
            stretch_days = []
            stretch_clips = []
            stretch_start = None

        for day in sorted_days:
            day_clips = by_day[day]
            if len(day_clips) >= threshold:
                flush_stretch()
                groups.append(VideoGroup(group_id=f"day_{day}", name=day, clips=list(day_clips)))
            else:
                d_obj = date.fromisoformat(day)
                if stretch_start is not None:
                    same_month = (d_obj.year, d_obj.month) == (stretch_start.year, stretch_start.month)
                    within_span = (d_obj - stretch_start).days <= 14
                    if not same_month or not within_span:
                        flush_stretch()
                if stretch_start is None:
                    stretch_start = d_obj
                stretch_days.append(day)
                stretch_clips.extend(day_clips)
        flush_stretch()

    groups.sort(key=lambda g: min(c.creation_dt for c in g.clips))
    groups.append(VideoGroup(group_id="misc", name="Misc", is_misc=True, clips=[]))
    return groups


def build_initial_groups(
    clips: list[VideoClip],
    mode: str = "smart_month",
    min_clips_per_day: int = 5,
) -> list[VideoGroup]:
    return build_groups(clips, mode=mode, min_clips_per_day=min_clips_per_day)


def _unique_group_id(base_id: str, used_ids: set[str]) -> str:
    if base_id not in used_ids:
        return base_id
    while True:
        cand = f"{base_id}_{uuid.uuid4().hex[:6]}"
        if cand not in used_ids:
            return cand


def _unique_group_name(base_name: str, used_names: set[str]) -> str:
    if base_name not in used_names:
        return base_name
    idx = 2
    while f"{base_name} #{idx}" in used_names:
        idx += 1
    return f"{base_name} #{idx}"


def add_clips_to_groups(
    existing_groups: list[VideoGroup],
    new_clips: list[VideoClip],
    mode: str,
    min_clips_per_day: int,
    folder_name: str,
    strategy: str,
) -> list[VideoGroup]:
    """Incrementally adds new_clips into existing_groups without resetting manual edits.

    strategy:
      - "separate": new clips form their own tagged groups alongside existing groups.
      - "merge": new clips join matching existing day/month groups; unmatched form new groups.
    """
    groups = list(existing_groups)
    misc = next((g for g in groups if g.is_misc), None)
    if misc is None:
        misc = VideoGroup(group_id="misc", name="Misc", is_misc=True, clips=[])
        groups.append(misc)

    if not new_clips:
        return groups

    norm_mode = _normalize_grouping_mode(mode)
    used_ids = {g.group_id for g in groups}
    used_names = {g.display_name for g in groups}

    if strategy == "separate":
        fresh = [
            g for g in build_groups(new_clips, mode=norm_mode, min_clips_per_day=min_clips_per_day)
            if not g.is_misc and g.clips
        ]
        tag = folder_name.strip() or "New"
        for ng in fresh:
            ng.group_id = _unique_group_id(f"sep_{ng.group_id}", used_ids)
            used_ids.add(ng.group_id)
            ng.name = _unique_group_name(f"{ng.name} ({tag})", used_names)
            used_names.add(ng.name)
            groups.append(ng)
    else:
        day_lookup: dict[str, VideoGroup] = {}
        month_lookup: dict[str, VideoGroup] = {}
        for g in groups:
            if g.is_misc:
                continue
            if g.group_id.startswith("day_") and len(g.name) == 10:
                day_lookup.setdefault(g.name, g)
            elif g.group_id.startswith("month_misc_"):
                ym = g.group_id[len("month_misc_"):][:7]
                month_lookup.setdefault(ym, g)

        touched: set[str] = set()
        unmatched: list[VideoClip] = []
        for clip in new_clips:
            day = clip.original_day
            ym = day[:7]
            if day in day_lookup:
                day_lookup[day].clips.append(clip)
                touched.add(day_lookup[day].group_id)
            elif norm_mode == "smart_month" and ym in month_lookup:
                month_lookup[ym].clips.append(clip)
                touched.add(month_lookup[ym].group_id)
            else:
                unmatched.append(clip)

        for g in groups:
            if g.group_id in touched:
                g.clips.sort(key=lambda c: (c.creation_dt, c.filename))

        if unmatched:
            fresh = [
                g for g in build_groups(unmatched, mode=norm_mode, min_clips_per_day=min_clips_per_day)
                if not g.is_misc and g.clips
            ]
            for ng in fresh:
                existing_match = next(
                    (g for g in groups if not g.is_misc and (g.group_id == ng.group_id or g.name == ng.name)),
                    None,
                )
                if existing_match is not None:
                    existing_match.clips.extend(ng.clips)
                    existing_match.clips.sort(key=lambda c: (c.creation_dt, c.filename))
                else:
                    ng.group_id = _unique_group_id(ng.group_id, used_ids)
                    used_ids.add(ng.group_id)
                    ng.name = _unique_group_name(ng.name, used_names)
                    used_names.add(ng.name)
                    groups.append(ng)

    normal = [g for g in groups if not g.is_misc and g.clips]
    normal.sort(key=lambda g: min(c.creation_dt for c in g.clips))
    return normal + [misc]


@dataclass
class SessionData:
    source_folders: list[Path]
    output_dir: Optional[Path]
    all_clips: list[VideoClip]
    groups: list[VideoGroup]
    current_group_id: Optional[str]
    grouping_mode: str
    threshold: int
    hide_short: bool
    strict_fps: bool
    has_manual_edits: bool
    missing_paths: list[str] = field(default_factory=list)


def _clip_to_dict(clip: VideoClip) -> dict:
    try:
        mtime_ns = clip.path.stat().st_mtime_ns
    except OSError:
        mtime_ns = 0
    return {
        "path": str(clip.path),
        "filename": clip.filename,
        "size_bytes": clip.size_bytes,
        "mtime_ns": mtime_ns,
        "duration": clip.duration,
        "creation_dt": clip.creation_dt.isoformat(),
        "orientation": clip.orientation,
        "display_w": clip.display_w,
        "display_h": clip.display_h,
        "avg_fps": clip.avg_fps,
        "spec": asdict(clip.spec),
        "original_day": clip.original_day,
        "camera_source": clip.camera_source,
        "date_source": clip.date_source,
    }


def _clip_from_dict(data: dict) -> Optional[VideoClip]:
    p = Path(data["path"])
    if not p.is_file():
        return None
    try:
        st = p.stat()
    except OSError:
        return None

    saved_size = data.get("size_bytes")
    saved_mtime = data.get("mtime_ns", 0)
    if st.st_size == saved_size and (saved_mtime == 0 or st.st_mtime_ns == saved_mtime):
        try:
            spec = SpecKey(**data["spec"])
            dt = datetime.fromisoformat(data["creation_dt"])
            return VideoClip(
                path=p,
                filename=data.get("filename", p.name),
                size_bytes=int(saved_size),
                duration=float(data["duration"]),
                creation_dt=dt,
                orientation=data["orientation"],
                display_w=int(data["display_w"]),
                display_h=int(data["display_h"]),
                avg_fps=float(data["avg_fps"]),
                spec=spec,
                original_day=data.get("original_day", dt.strftime("%Y-%m-%d")),
                camera_source=data.get("camera_source", "Other"),
                date_source=data.get("date_source", "Metadata"),
            )
        except (KeyError, TypeError, ValueError):
            pass

    return probe_video(p)


def save_session(
    session_path: Path,
    *,
    source_folders: list[Path],
    output_dir: Optional[Path],
    all_clips: list[VideoClip],
    groups: list[VideoGroup],
    current_group_id: Optional[str],
    grouping_mode: str,
    threshold: int,
    hide_short: bool,
    strict_fps: bool,
    has_manual_edits: bool,
) -> None:
    """Persists source folders, probed clip metadata, and manual group edits to JSON."""
    payload = {
        "version": 1,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "source_folders": [str(p) for p in source_folders],
        "output_dir": str(output_dir) if output_dir else None,
        "settings": {
            "grouping_mode": _normalize_grouping_mode(grouping_mode),
            "threshold": int(threshold),
            "hide_short": bool(hide_short),
            "strict_fps": bool(strict_fps),
        },
        "has_manual_edits": bool(has_manual_edits),
        "current_group_id": current_group_id,
        "clips": [_clip_to_dict(c) for c in all_clips],
        "groups": [
            {
                "group_id": g.group_id,
                "name": g.name,
                "is_misc": g.is_misc,
                "custom_name": g.custom_name,
                "included": g.included,
                "clip_paths": [str(c.path) for c in g.clips],
                "excluded_subgroups": [[ori, asdict(spec)] for ori, spec in g.excluded_subgroups],
            }
            for g in groups
        ],
    }
    session_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_session(session_path: Path) -> SessionData:
    """Restores a saved session JSON without re-probing unchanged files."""
    raw = json.loads(session_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ValueError("Unsupported or invalid session file format.")

    all_clips: list[VideoClip] = []
    clip_by_key: dict[str, VideoClip] = {}
    missing_paths: list[str] = []

    for c_dict in raw.get("clips", []):
        clip = _clip_from_dict(c_dict)
        if clip is None:
            missing_paths.append(str(c_dict.get("path", "")))
            continue
        key = _normalize_path_key(clip.path)
        if key not in clip_by_key:
            clip_by_key[key] = clip
            all_clips.append(clip)
    all_clips.sort(key=lambda c: (c.creation_dt, c.filename))

    groups: list[VideoGroup] = []
    for g_dict in raw.get("groups", []):
        g_clips: list[VideoClip] = []
        seen_in_grp: set[str] = set()
        for cp in g_dict.get("clip_paths", []):
            key = _normalize_path_key(Path(cp))
            clip = clip_by_key.get(key)
            if clip is not None and key not in seen_in_grp:
                seen_in_grp.add(key)
                g_clips.append(clip)
        g_clips.sort(key=lambda c: (c.creation_dt, c.filename))

        excluded: set[tuple[str, SpecKey]] = set()
        for item in g_dict.get("excluded_subgroups", []):
            if isinstance(item, (list, tuple)) and len(item) == 2:
                ori, spec_d = item
                try:
                    excluded.add((str(ori), SpecKey(**spec_d)))
                except TypeError:
                    pass

        is_misc = bool(g_dict.get("is_misc", False))
        if not is_misc and not g_clips:
            continue

        groups.append(
            VideoGroup(
                group_id=str(g_dict["group_id"]),
                name=str(g_dict["name"]),
                is_misc=is_misc,
                custom_name=bool(g_dict.get("custom_name", False)),
                included=bool(g_dict.get("included", True)),
                clips=g_clips,
                excluded_subgroups=excluded,
            )
        )

    misc = next((g for g in groups if g.is_misc), None)
    if misc is None:
        misc = VideoGroup(group_id="misc", name="Misc", is_misc=True, clips=[])
    normal = [g for g in groups if not g.is_misc and g.clips]
    normal.sort(key=lambda g: min(c.creation_dt for c in g.clips))
    ordered_groups = normal + [misc]

    settings = raw.get("settings", {})
    out_raw = raw.get("output_dir")
    cur_gid = raw.get("current_group_id")
    if cur_gid not in {g.group_id for g in ordered_groups}:
        cur_gid = ordered_groups[0].group_id if ordered_groups else None

    return SessionData(
        source_folders=[Path(p) for p in raw.get("source_folders", [])],
        output_dir=Path(out_raw) if out_raw else None,
        all_clips=all_clips,
        groups=ordered_groups,
        current_group_id=cur_gid,
        grouping_mode=_normalize_grouping_mode(str(settings.get("grouping_mode", "smart_month"))),
        threshold=max(2, min(20, int(settings.get("threshold", 5)))),
        hide_short=bool(settings.get("hide_short", True)),
        strict_fps=bool(settings.get("strict_fps", True)),
        has_manual_edits=bool(raw.get("has_manual_edits", False)),
        missing_paths=missing_paths,
    )


def _run_thumb_ffmpeg(cmd: list[str], out_png: Path, timeout: int = 15) -> bool:
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return res.returncode == 0 and out_png.exists() and out_png.stat().st_size > 0
    except Exception:
        return False


def generate_clip_thumbnails(clip: VideoClip) -> list[Optional[Path]]:
    """Extracts 3 PNG preview frames (15%, 50%, 85%), safe for 10-bit HDR HEVC."""
    stat = clip.path.stat()
    sig_raw = f"v2|{clip.path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}".encode("utf-8")
    sig = hashlib.sha1(sig_raw).hexdigest()[:16]

    vf_filter = "scale=240:180:force_original_aspect_ratio=decrease,format=rgb24"
    fractions = (0.15, 0.50, 0.85)
    results: list[Optional[Path]] = []
    for idx, frac in enumerate(fractions):
        out_png = THUMB_CACHE_DIR / f"{sig}_{idx}.png"
        if out_png.exists() and out_png.stat().st_size > 0:
            results.append(out_png)
            continue

        seek_sec = max(0.0, clip.duration * frac) if clip.duration > 0.6 else 0.0
        fast_cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{seek_sec:.3f}",
            "-i", str(clip.path),
            "-map", "0:v:0",
            "-frames:v", "1",
            "-vf", vf_filter,
            str(out_png),
        ]
        ok = _run_thumb_ffmpeg(fast_cmd, out_png)
        if not ok and seek_sec > 0.0:
            # Fallback 1: accurate decode seek without fast input -ss
            accurate_cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(clip.path),
                "-ss", f"{seek_sec:.3f}",
                "-map", "0:v:0",
                "-frames:v", "1",
                "-vf", vf_filter,
                str(out_png),
            ]
            ok = _run_thumb_ffmpeg(accurate_cmd, out_png)
        if not ok:
            # Fallback 2: decode first available video frame with no -ss seeking
            no_seek_cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(clip.path),
                "-map", "0:v:0",
                "-frames:v", "1",
                "-vf", vf_filter,
                str(out_png),
            ]
            ok = _run_thumb_ffmpeg(no_seek_cmd, out_png)

        results.append(out_png if ok else None)

    clip.thumb_paths = results
    clip.thumbs_loaded = True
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