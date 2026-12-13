from __future__ import annotations

import os
import shutil
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from engine import (
    GROUPING_MODES,
    ExportResult,
    SessionData,
    SubGroup,
    VideoClip,
    VideoGroup,
    add_clips_to_groups,
    build_groups,
    build_output_filename,
    check_ffmpeg_tools,
    export_subgroup,
    format_duration,
    format_size,
    generate_clip_thumbnails,
    load_session,
    save_session,
    scan_folder,
)

STYLESHEET = """
QMainWindow, QWidget {
    background-color: #16181d;
    color: #e6e8ec;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QPushButton {
    background-color: #262a33;
    border: 1px solid #383e4c;
    border-radius: 6px;
    padding: 6px 12px;
    color: #eef0f4;
}
QPushButton:hover {
    background-color: #323744;
    border-color: #4f586c;
}
QPushButton:disabled {
    background-color: #1e2128;
    color: #6b7280;
    border-color: #282c34;
}
QPushButton#primaryBtn {
    background-color: #2563eb;
    border: 1px solid #3b82f6;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#dangerBtn {
    background-color: #3a2328;
    border-color: #7f1d1d;
    color: #fca5a5;
}
QPushButton#dangerBtn:hover {
    background-color: #522931;
}
QListWidget {
    background-color: #1d2027;
    border: 1px solid #2e3340;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}
QListWidget::item {
    padding: 8px 10px;
    border-radius: 6px;
    margin-bottom: 3px;
}
QListWidget::item:selected {
    background-color: #2563eb;
    color: #ffffff;
}
QListWidget::item:hover:!selected {
    background-color: #272b36;
}
QTabWidget::pane {
    border: 1px solid #2e3340;
    border-radius: 8px;
    background-color: #1a1d24;
    top: -1px;
}
QTabBar::tab {
    background-color: #1d2027;
    border: 1px solid #2e3340;
    padding: 8px 18px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
    color: #9ca3af;
}
QTabBar::tab:selected {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
}
QFrame#subgroupFrame {
    background-color: #20242d;
    border: 1px solid #323846;
    border-radius: 10px;
}
QFrame#subgroupWarnFrame {
    background-color: #23211d;
    border: 1px solid #854d0e;
    border-radius: 10px;
}
QFrame#clipCard {
    background-color: #181b22;
    border: 1px solid #2c313d;
    border-radius: 8px;
}
QLabel#thumbBox {
    background-color: #0e1014;
    border: 1px solid #2b303b;
    border-radius: 4px;
    color: #6b7280;
    font-size: 11px;
}
QLabel#badgeSpec {
    background-color: #293142;
    color: #93c5fd;
    padding: 3px 8px;
    border-radius: 4px;
    font-weight: 600;
    font-size: 12px;
}
QLabel#badgeWarn {
    background-color: #422006;
    color: #fcd34d;
    padding: 3px 8px;
    border-radius: 4px;
    font-weight: 600;
    font-size: 12px;
}
QLabel#mutedText {
    color: #9ca3af;
    font-size: 12px;
}
QLabel#badgeCameraDJI {
    background-color: #164e63;
    color: #67e8f9;
    padding: 2px 7px;
    border-radius: 4px;
    font-weight: 600;
    font-size: 11px;
}
QLabel#badgeCameraIPhone {
    background-color: #1e3a8a;
    color: #93c5fd;
    padding: 2px 7px;
    border-radius: 4px;
    font-weight: 600;
    font-size: 11px;
}
QLabel#badgeCameraOther {
    background-color: #272a34;
    color: #d1d5db;
    padding: 2px 7px;
    border-radius: 4px;
    font-weight: 600;
    font-size: 11px;
}
QLabel#badgeDate {
    background-color: #232732;
    color: #9ca3af;
    padding: 2px 7px;
    border-radius: 4px;
    font-size: 11px;
}
QLabel#badgeDateWarn {
    background-color: #451a03;
    border: 1px solid #d97706;
    color: #fbbf24;
    padding: 2px 7px;
    border-radius: 4px;
    font-weight: 600;
    font-size: 11px;
}
QFrame#batchBar {
    background-color: #1d2028;
    border: 1px solid #2e3340;
    border-radius: 8px;
}
QComboBox, QSpinBox {
    background-color: #222630;
    border: 1px solid #383e4c;
    border-radius: 6px;
    padding: 4px 10px;
    color: #eef0f4;
    min-height: 22px;
}
QComboBox:hover, QSpinBox:hover {
    border-color: #4f586c;
}
QComboBox:disabled, QSpinBox:disabled {
    background-color: #1a1d24;
    color: #6b7280;
    border-color: #282c34;
}
QComboBox QAbstractItemView {
    background-color: #222630;
    border: 1px solid #383e4c;
    color: #eef0f4;
    selection-background-color: #2563eb;
}
QScrollArea {
    border: none;
    background: transparent;
}
QProgressBar {
    border: 1px solid #323846;
    border-radius: 5px;
    background-color: #1d2027;
    text-align: center;
    height: 18px;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 4px;
}
"""


class ScanWorker(QThread):
    progress = Signal(int, int, str)
    finished_scan = Signal(object, list, str)

    def __init__(
        self,
        folder: Path,
        existing_paths: Optional[set[Path]] = None,
        strategy: str = "regroup",
    ):
        super().__init__()
        self.folder = folder
        self.existing_paths = existing_paths or set()
        self.strategy = strategy

    def run(self) -> None:
        clips = scan_folder(
            self.folder,
            progress_cb=lambda i, t, n: self.progress.emit(i, t, n),
            existing_paths=self.existing_paths,
        )
        self.finished_scan.emit(self.folder, clips, self.strategy)


class ThumbWorker(QThread):
    thumb_ready = Signal(str, list)

    def __init__(self, clips: list[VideoClip]):
        super().__init__()
        self.clips = clips
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        max_workers = max(2, min(6, (os.cpu_count() or 4)))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(generate_clip_thumbnails, clip): clip for clip in self.clips}
            for fut in as_completed(futures):
                if self._stop:
                    for pending in futures:
                        pending.cancel()
                    break
                clip = futures[fut]
                try:
                    paths = fut.result()
                    self.thumb_ready.emit(str(clip.path), paths)
                except Exception:
                    clip.thumbs_loaded = True
                    self.thumb_ready.emit(str(clip.path), [None, None, None])


class ExportWorker(QThread):
    progress = Signal(int, int, str)
    finished_export = Signal(list)

    def __init__(self, jobs: list[tuple[SubGroup, Path]]):
        super().__init__()
        self.jobs = jobs

    def run(self) -> None:
        results: list[ExportResult] = []
        total = len(self.jobs)
        for idx, (subgroup, out_path) in enumerate(self.jobs, start=1):
            self.progress.emit(idx, total, f"Merging {out_path.name} ({len(subgroup.clips)} clips)...")
            res = export_subgroup(subgroup, out_path)
            results.append(res)
        self.finished_export.emit(results)


class ClipCard(QFrame):
    play_clicked = Signal(object)
    misc_clicked = Signal(object)
    move_clicked = Signal(object)
    selection_changed = Signal(object, bool)

    def __init__(self, clip: VideoClip, is_in_misc: bool, is_selected: bool = False):
        super().__init__()
        self.setObjectName("clipCard")
        self.clip = clip
        self.thumb_labels: list[QLabel] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(12)

        # Batch selection checkbox on the left
        self.select_cb = QCheckBox()
        self.select_cb.setChecked(is_selected)
        self.select_cb.setToolTip("Select clip for batch actions")
        self.select_cb.toggled.connect(lambda checked: self.selection_changed.emit(self.clip, checked))
        root.addWidget(self.select_cb)

        # 3-frame filmstrip preview
        strip_layout = QHBoxLayout()
        strip_layout.setSpacing(6)
        for _ in range(3):
            lbl = QLabel("Loading...")
            lbl.setObjectName("thumbBox")
            lbl.setFixedSize(120, 76)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.thumb_labels.append(lbl)
            strip_layout.addWidget(lbl)
        root.addLayout(strip_layout)

        self.update_thumbnails(clip.thumb_paths, clip.thumbs_loaded)

        # Metadata block
        info_layout = QVBoxLayout()
        info_layout.setSpacing(3)

        title_row = QHBoxLayout()
        title_row.setSpacing(6)

        title_lbl = QLabel(f"<b>{clip.filename}</b>")
        title_lbl.setToolTip(str(clip.path))

        cam_badge = QLabel(clip.camera_source)
        if clip.camera_source == "DJI":
            cam_badge.setObjectName("badgeCameraDJI")
        elif clip.camera_source == "iPhone":
            cam_badge.setObjectName("badgeCameraIPhone")
        else:
            cam_badge.setObjectName("badgeCameraOther")

        date_badge = QLabel(clip.date_source)
        if "⚠" in clip.date_source:
            date_badge.setObjectName("badgeDateWarn")
            date_badge.setToolTip(
                "No embedded camera date found; using filesystem modified time (may reflect copy date)."
            )
        else:
            date_badge.setObjectName("badgeDate")
            date_badge.setToolTip(f"Timestamp source: {clip.date_source}")

        title_row.addWidget(title_lbl)
        title_row.addWidget(cam_badge)
        title_row.addWidget(date_badge)
        title_row.addStretch()

        meta_lbl = QLabel(
            f"{clip.creation_dt.strftime('%Y-%m-%d  %I:%M:%S %p')} · "
            f"{format_duration(clip.duration)} · {format_size(clip.size_bytes)} · "
            f"{clip.avg_fps:.1f}fps"
        )
        meta_lbl.setObjectName("mutedText")
        meta_lbl.setWordWrap(True)

        dims_lbl = QLabel(
            f"{clip.display_w}×{clip.display_h} ({clip.orientation}) · "
            f"Raw {clip.spec.coded_w}×{clip.spec.coded_h} · {clip.spec.rotation_label}"
        )
        dims_lbl.setObjectName("mutedText")
        dims_lbl.setWordWrap(True)

        info_layout.addLayout(title_row)
        info_layout.addWidget(meta_lbl)
        info_layout.addWidget(dims_lbl)
        info_layout.addStretch()
        root.addLayout(info_layout, 1)

        # Quick actions
        btn_layout = QVBoxLayout()
        btn_layout.setSpacing(5)

        play_btn = QPushButton("▶ Play")
        play_btn.setFixedWidth(104)
        play_btn.clicked.connect(lambda: self.play_clicked.emit(self.clip))

        misc_btn = QPushButton("↩ Restore" if is_in_misc else "→ Misc")
        misc_btn.setFixedWidth(104)
        if not is_in_misc:
            misc_btn.setObjectName("dangerBtn")
        misc_btn.clicked.connect(lambda: self.misc_clicked.emit(self.clip))

        move_btn = QPushButton("Move to...")
        move_btn.setFixedWidth(104)
        move_btn.clicked.connect(lambda: self.move_clicked.emit(self.clip))

        btn_layout.addWidget(play_btn)
        btn_layout.addWidget(misc_btn)
        btn_layout.addWidget(move_btn)
        root.addLayout(btn_layout)

    def update_thumbnails(self, thumb_paths: list[Optional[Path]], loaded: bool = True) -> None:
        for lbl, tpath in zip(self.thumb_labels, thumb_paths):
            if tpath and tpath.exists():
                pix = QPixmap(str(tpath))
                if not pix.isNull():
                    scaled = pix.scaled(
                        116,
                        72,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    lbl.setPixmap(scaled)
                    lbl.setText("")
                    continue
            lbl.setText("No preview" if loaded else "Loading...")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("iPhone + DJI Lossless Video Organizer & Merger")
        self.resize(1380, 860)

        self.source_folders: list[Path] = []
        self.output_dir: Optional[Path] = None
        self.all_clips: list[VideoClip] = []
        self.groups: list[VideoGroup] = []
        self.current_group_id: Optional[str] = None
        self.visible_cards: dict[str, ClipCard] = {}
        self.selected_clip_keys: set[str] = set()
        self.has_manual_edits: bool = False
        self.last_session_path: Optional[Path] = None
        self._last_grouping_idx: int = 0
        self._last_threshold: int = 5

        self.scan_worker: Optional[ScanWorker] = None
        self.thumb_worker: Optional[ThumbWorker] = None
        self._retiring_thumb_workers: list[ThumbWorker] = []
        self.export_worker: Optional[ExportWorker] = None

        self._build_ui()

        ok, msg = check_ffmpeg_tools()
        if not ok:
            QMessageBox.critical(
                self,
                "FFmpeg Not Found",
                f"{msg}\n\nInstall FFmpeg (e.g. 'winget install Gyan.FFmpeg') and restart the app.",
            )

    @property
    def strict_fps(self) -> bool:
        return self.strict_fps_cb.isChecked()

    @property
    def grouping_mode(self) -> str:
        return str(self.group_mode_combo.currentData() or "smart_month")

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(8)

        # --- Top Toolbar Row 1: Sources, Output, Export ---
        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)

        self.add_folder_btn = QPushButton("+ Add Folder")
        self.add_folder_btn.clicked.connect(self.add_source_folder)

        self.clear_all_btn = QPushButton("Clear All")
        self.clear_all_btn.setEnabled(False)
        self.clear_all_btn.clicked.connect(self.clear_all_sources)

        self.src_summary_lbl = QLabel("0 folders · 0 videos")
        self.src_summary_lbl.setObjectName("mutedText")
        self.src_summary_lbl.setToolTip("No source folders added yet")

        self.out_btn = QPushButton("Select Output Folder")
        self.out_btn.clicked.connect(self.choose_output_folder)
        self.out_label = QLabel("Output folder: (will ask before export)")
        self.out_label.setObjectName("mutedText")

        self.export_btn = QPushButton("Export All Lossless")
        self.export_btn.setObjectName("primaryBtn")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self.start_export)

        top_bar.addWidget(self.add_folder_btn)
        top_bar.addWidget(self.clear_all_btn)
        top_bar.addWidget(self.src_summary_lbl, 1)
        top_bar.addWidget(self.out_btn)
        top_bar.addWidget(self.out_label, 1)
        top_bar.addWidget(self.export_btn)
        main_layout.addLayout(top_bar)

        # --- Top Toolbar Row 2: Live Grouping & Lossless Options ---
        controls_bar = QHBoxLayout()
        controls_bar.setSpacing(10)

        controls_bar.addWidget(QLabel("Grouping:"))
        self.group_mode_combo = QComboBox()
        for mode_key, mode_label in GROUPING_MODES:
            self.group_mode_combo.addItem(mode_label, mode_key)
        self.group_mode_combo.setCurrentIndex(0)
        self.group_mode_combo.currentIndexChanged.connect(self.on_grouping_controls_changed)

        controls_bar.addWidget(self.group_mode_combo)
        controls_bar.addWidget(QLabel("Min clips/day:"))

        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(2, 20)
        self.threshold_spin.setValue(5)
        self.threshold_spin.setToolTip("Days with fewer than N total clips roll up according to the grouping mode")
        self.threshold_spin.valueChanged.connect(self.on_grouping_controls_changed)
        controls_bar.addWidget(self.threshold_spin)

        controls_bar.addStretch(1)

        self.skip_short_cb = QCheckBox("Hide < 3s")
        self.skip_short_cb.setToolTip("Exclude short iPhone Live Photo .MOV clips under 3 seconds")
        self.skip_short_cb.setChecked(True)
        self.skip_short_cb.stateChanged.connect(self.rebuild_groups_from_filter)

        self.strict_fps_cb = QCheckBox("Strict FPS Split")
        self.strict_fps_cb.setToolTip(
            "Unchecked: merges iPhone Auto-FPS/VFR clips (30/50/60fps) together.\n"
            "Checked (default): splits 30fps, 50fps, and 60fps into separate files."
        )
        self.strict_fps_cb.setChecked(True)
        self.strict_fps_cb.stateChanged.connect(self.on_strict_fps_changed)

        self.reset_btn = QPushButton("Reset Groups")
        self.reset_btn.setEnabled(False)
        self.reset_btn.clicked.connect(self.confirm_reset_groups)

        self.save_session_btn = QPushButton("Save Session...")
        self.save_session_btn.setEnabled(False)
        self.save_session_btn.setToolTip("Save loaded folders, groups, Misc, and exclusions to a JSON file")
        self.save_session_btn.clicked.connect(self.save_session_dialog)

        self.load_session_btn = QPushButton("Load Session...")
        self.load_session_btn.setToolTip("Restore a previously saved organizing session without re-scanning")
        self.load_session_btn.clicked.connect(self.load_session_dialog)

        controls_bar.addWidget(self.skip_short_cb)
        controls_bar.addWidget(self.strict_fps_cb)
        controls_bar.addWidget(self.reset_btn)
        controls_bar.addWidget(self.save_session_btn)
        controls_bar.addWidget(self.load_session_btn)
        main_layout.addLayout(controls_bar)

        # --- Main Splitter ---
        splitter = QSplitter(Qt.Orientation.Horizontal)
        main_layout.addWidget(splitter, 1)

        # Left Sidebar: Day/Trip Groups
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 6, 0)
        left_layout.setSpacing(8)

        sidebar_title = QLabel("<b>Date & Event Groups</b>  (Ctrl/Shift-click to merge)")
        left_layout.addWidget(sidebar_title)

        self.group_list = QListWidget()
        self.group_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.group_list.itemSelectionChanged.connect(self.on_group_selection_changed)
        left_layout.addWidget(self.group_list, 1)

        grp_btns_1 = QHBoxLayout()
        self.merge_days_btn = QPushButton("Merge Selected Days...")
        self.merge_days_btn.setEnabled(False)
        self.merge_days_btn.clicked.connect(self.merge_selected_groups)

        self.rename_btn = QPushButton("Rename")
        self.rename_btn.setEnabled(False)
        self.rename_btn.clicked.connect(self.rename_selected_group)

        grp_btns_1.addWidget(self.merge_days_btn)
        grp_btns_1.addWidget(self.rename_btn)
        left_layout.addLayout(grp_btns_1)

        self.split_day_btn = QPushButton("Split Group Back by Day")
        self.split_day_btn.setEnabled(False)
        self.split_day_btn.clicked.connect(self.split_group_by_day)
        left_layout.addWidget(self.split_day_btn)

        left_panel.setMinimumWidth(300)
        splitter.addWidget(left_panel)

        # Right Area: Active Group Details + Batch Bar + Landscape/Portrait Tabs
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(8)

        header_row = QHBoxLayout()
        self.group_title_lbl = QLabel("<h3>Add a source folder to begin</h3>")
        self.group_include_cb = QCheckBox("Include group in export")
        self.group_include_cb.setVisible(False)
        self.group_include_cb.toggled.connect(self.on_group_include_toggled)
        header_row.addWidget(self.group_title_lbl, 1)
        header_row.addWidget(self.group_include_cb)
        right_layout.addLayout(header_row)

        # Batch-action bar directly above the Landscape/Portrait tabs
        batch_bar = QFrame()
        batch_bar.setObjectName("batchBar")
        batch_layout = QHBoxLayout(batch_bar)
        batch_layout.setContentsMargins(10, 6, 10, 6)
        batch_layout.setSpacing(8)

        self.select_all_tab_btn = QPushButton("Select All in Tab")
        self.select_all_tab_btn.setEnabled(False)
        self.select_all_tab_btn.clicked.connect(self.select_all_in_current_tab)

        self.clear_sel_btn = QPushButton("Clear Selection")
        self.clear_sel_btn.setEnabled(False)
        self.clear_sel_btn.clicked.connect(self.clear_clip_selection)

        self.batch_move_btn = QPushButton("Move Selected to Group...")
        self.batch_move_btn.setEnabled(False)
        self.batch_move_btn.clicked.connect(self.move_selected_to_group)

        self.batch_misc_btn = QPushButton("Send Selected to Misc")
        self.batch_misc_btn.setObjectName("dangerBtn")
        self.batch_misc_btn.setEnabled(False)
        self.batch_misc_btn.clicked.connect(self.send_selected_to_misc)

        self.batch_count_lbl = QLabel("0 selected")
        self.batch_count_lbl.setObjectName("mutedText")

        batch_layout.addWidget(self.select_all_tab_btn)
        batch_layout.addWidget(self.clear_sel_btn)
        batch_layout.addWidget(self.batch_move_btn)
        batch_layout.addWidget(self.batch_misc_btn)
        batch_layout.addStretch(1)
        batch_layout.addWidget(self.batch_count_lbl)
        right_layout.addWidget(batch_bar)

        self.tabs = QTabWidget()
        self.land_scroll = QScrollArea()
        self.land_scroll.setWidgetResizable(True)
        self.port_scroll = QScrollArea()
        self.port_scroll.setWidgetResizable(True)

        self.tabs.addTab(self.land_scroll, "Landscape (0)")
        self.tabs.addTab(self.port_scroll, "Portrait (0)")
        self.tabs.currentChanged.connect(lambda _: self._update_batch_bar())
        right_layout.addWidget(self.tabs, 1)

        splitter.addWidget(right_panel)
        splitter.setSizes([320, 1040])

        # --- Bottom Status & Export Bar ---
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(12)

        self.status_lbl = QLabel("Ready. Original source files are never modified or deleted.")
        self.status_lbl.setObjectName("mutedText")

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(260)
        self.progress_bar.setVisible(False)

        self.plan_lbl = QLabel("")
        self.plan_lbl.setStyleSheet("font-weight: 600; color: #93c5fd;")

        bottom_bar.addWidget(self.status_lbl, 1)
        bottom_bar.addWidget(self.plan_lbl)
        bottom_bar.addWidget(self.progress_bar)
        main_layout.addLayout(bottom_bar)

    # ---------------- Folder Selection & Scanning ----------------

    def _set_controls_busy(self, busy: bool) -> None:
        has_clips = bool(self.all_clips)
        self.add_folder_btn.setEnabled(not busy)
        self.out_btn.setEnabled(not busy)
        self.clear_all_btn.setEnabled(not busy and (has_clips or bool(self.source_folders)))
        self.reset_btn.setEnabled(not busy and has_clips)
        self.save_session_btn.setEnabled(not busy and has_clips)
        self.load_session_btn.setEnabled(not busy)
        self.group_mode_combo.setEnabled(not busy)
        self.threshold_spin.setEnabled(not busy and self.grouping_mode != "by_day")
        self.skip_short_cb.setEnabled(not busy)
        self.strict_fps_cb.setEnabled(not busy)
        if busy:
            self.export_btn.setEnabled(False)
        else:
            self.export_btn.setEnabled(len(self._collect_export_jobs(self.output_dir)) > 0)

    def _update_source_summary(self) -> None:
        n_folders = len(self.source_folders)
        n_clips = len(self.all_clips)
        self.src_summary_lbl.setText(
            f"{n_folders} folder{'s' if n_folders != 1 else ''} · "
            f"{n_clips} video{'s' if n_clips != 1 else ''}"
        )
        if self.source_folders:
            self.src_summary_lbl.setToolTip(
                "Source folders:\n" + "\n".join(str(p) for p in self.source_folders)
            )
        else:
            self.src_summary_lbl.setToolTip("No source folders added yet")
        self.clear_all_btn.setEnabled(n_folders > 0 or n_clips > 0)
        self.save_session_btn.setEnabled(n_clips > 0)

    def _retire_thumb_worker(self) -> None:
        if self.thumb_worker and self.thumb_worker.isRunning():
            old = self.thumb_worker
            old.stop()
            try:
                old.finished.disconnect()
            except (RuntimeError, TypeError):
                pass
            old.finished.connect(
                lambda w=old: self._retiring_thumb_workers.remove(w)
                if w in self._retiring_thumb_workers
                else None
            )
            self._retiring_thumb_workers.append(old)
            self.thumb_worker = None

    def _ask_add_folder_strategy(self, folder: Path) -> Optional[str]:
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Question)
        msg.setWindowTitle("Add Source Folder")
        msg.setText(
            f"You have manual group edits.\n"
            f"How should videos from '{folder.name}' be added?"
        )
        msg.setInformativeText(
            "• Add as Separate Groups: Keeps all existing groups & Misc untouched; puts new clips in tagged groups you can merge later.\n"
            "• Merge into Matching Groups: Keeps your edits & Misc; adds new clips into matching day/month groups.\n"
            "• Regroup Everything Fresh: Resets manual edits and regroups all clips chronologically."
        )
        sep_btn = msg.addButton("Add as Separate Groups", QMessageBox.ButtonRole.AcceptRole)
        merge_btn = msg.addButton("Merge into Matching Groups", QMessageBox.ButtonRole.ActionRole)
        regroup_btn = msg.addButton("Regroup Everything Fresh", QMessageBox.ButtonRole.DestructiveRole)
        msg.addButton(QMessageBox.StandardButton.Cancel)
        msg.setDefaultButton(sep_btn)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == sep_btn:
            return "separate"
        if clicked == merge_btn:
            return "merge"
        if clicked == regroup_btn:
            return "regroup"
        return None

    def add_source_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Add Folder with iPhone / DJI Videos")
        if not chosen:
            return
        folder = Path(chosen)

        strategy = "regroup"
        if self.has_manual_edits and self.all_clips:
            chosen_strategy = self._ask_add_folder_strategy(folder)
            if chosen_strategy is None:
                return
            strategy = chosen_strategy

        self._start_scan(folder, strategy=strategy)

    def clear_all_sources(self) -> None:
        if self.has_manual_edits:
            reply = QMessageBox.question(
                self,
                "Clear All",
                "Clear all loaded folders, clips, and manual group edits?",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self._retire_thumb_worker()
        self.source_folders.clear()
        self.all_clips.clear()
        self.groups.clear()
        self.current_group_id = None
        self.selected_clip_keys.clear()
        self.has_manual_edits = False
        self.last_session_path = None

        self._update_source_summary()
        self.refresh_sidebar()
        self.render_current_group()
        self.update_export_summary()
        self.reset_btn.setEnabled(False)
        self.status_lbl.setText("Cleared all folders and clips. Original source files are untouched.")

    def save_session_dialog(self) -> None:
        if not self.all_clips:
            return
        default_dir = self.last_session_path.parent if self.last_session_path else (
            self.output_dir or (self.source_folders[0] if self.source_folders else Path.cwd())
        )
        default_name = (
            self.last_session_path.name
            if self.last_session_path
            else f"merger_session_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
        )
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Save Organizing Session",
            str(default_dir / default_name),
            "Session Files (*.json)",
        )
        if not chosen:
            return
        out_path = Path(chosen)
        if out_path.suffix.lower() != ".json":
            out_path = out_path.with_suffix(".json")
        try:
            save_session(
                out_path,
                source_folders=self.source_folders,
                output_dir=self.output_dir,
                all_clips=self.all_clips,
                groups=self.groups,
                current_group_id=self.current_group_id,
                grouping_mode=self.grouping_mode,
                threshold=self.threshold_spin.value(),
                hide_short=self.skip_short_cb.isChecked(),
                strict_fps=self.strict_fps,
                has_manual_edits=self.has_manual_edits,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Save Session Failed", f"Could not save session:\n{exc}")
            return

        self.last_session_path = out_path
        self.status_lbl.setText(f"Session saved to {out_path.name}.")

    def load_session_dialog(self) -> None:
        if self.has_manual_edits:
            reply = QMessageBox.question(
                self,
                "Load Session",
                "Loading a saved session will replace your current workspace.\n\nContinue?",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        start_dir = str(
            self.last_session_path.parent
            if self.last_session_path
            else (self.source_folders[0] if self.source_folders else Path.cwd())
        )
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Load Organizing Session",
            start_dir,
            "Session Files (*.json)",
        )
        if not chosen:
            return

        session_path = Path(chosen)
        try:
            data = load_session(session_path)
        except Exception as exc:
            QMessageBox.critical(self, "Load Session Failed", f"Could not load session file:\n{exc}")
            return

        self._apply_loaded_session(data, session_path)

    def _apply_loaded_session(self, data: SessionData, session_path: Path) -> None:
        self._retire_thumb_worker()
        self.source_folders = data.source_folders
        self.output_dir = data.output_dir
        if self.output_dir:
            self.out_label.setText(f"Output: {self.output_dir}")
        else:
            self.out_label.setText("Output folder: (will ask before export)")

        self.all_clips = data.all_clips
        self.groups = data.groups
        self.current_group_id = data.current_group_id
        self.selected_clip_keys.clear()
        self.has_manual_edits = data.has_manual_edits
        self.last_session_path = session_path

        mode_idx = self.group_mode_combo.findData(data.grouping_mode)
        if mode_idx < 0:
            mode_idx = 0

        for widget in (self.group_mode_combo, self.threshold_spin, self.skip_short_cb, self.strict_fps_cb):
            widget.blockSignals(True)
        self.group_mode_combo.setCurrentIndex(mode_idx)
        self.threshold_spin.setValue(data.threshold)
        self.skip_short_cb.setChecked(data.hide_short)
        self.strict_fps_cb.setChecked(data.strict_fps)
        for widget in (self.group_mode_combo, self.threshold_spin, self.skip_short_cb, self.strict_fps_cb):
            widget.blockSignals(False)

        self._last_grouping_idx = mode_idx
        self._last_threshold = data.threshold
        self.threshold_spin.setEnabled(self.grouping_mode != "by_day")

        self._update_source_summary()
        self.refresh_sidebar()
        self.render_current_group()
        self.update_export_summary()
        self._set_controls_busy(False)

        if data.missing_paths:
            preview = "\n".join(data.missing_paths[:10])
            extra = f"\n...and {len(data.missing_paths) - 10} more." if len(data.missing_paths) > 10 else ""
            QMessageBox.warning(
                self,
                "Some Files Missing",
                f"{len(data.missing_paths)} file(s) from the saved session could not be found on disk and were skipped:\n\n{preview}{extra}",
            )

        pending_thumbs = [c for c in self.all_clips if not c.thumbs_loaded]
        if pending_thumbs:
            self.status_lbl.setText(
                f"Loaded session '{session_path.name}' ({len(self.all_clips)} videos). Loading cached previews..."
            )
            self.thumb_worker = ThumbWorker(pending_thumbs)
            self.thumb_worker.thumb_ready.connect(self._on_thumb_ready)
            self.thumb_worker.finished.connect(self._on_thumb_worker_finished)
            self.thumb_worker.start()
        else:
            self.status_lbl.setText(f"Loaded session '{session_path.name}' ({len(self.all_clips)} videos).")

    def choose_output_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Output Folder for Merged MP4 Files")
        if not chosen:
            return
        self.output_dir = Path(chosen)
        self.out_label.setText(f"Output: {self.output_dir}")
        self.update_export_summary()

    def _start_scan(self, folder: Path, strategy: str = "regroup") -> None:
        self._set_controls_busy(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.status_lbl.setText(f"Recursively scanning {folder.name} with ffprobe...")

        existing = {c.path for c in self.all_clips}
        self.scan_worker = ScanWorker(folder, existing_paths=existing, strategy=strategy)
        self.scan_worker.progress.connect(self._on_scan_progress)
        self.scan_worker.finished_scan.connect(self._on_scan_finished)
        self.scan_worker.start()

    def _on_scan_progress(self, current: int, total: int, filename: str) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(current)
        self.status_lbl.setText(f"Inspecting ({current}/{total}): {filename}")

    def _on_scan_finished(
        self,
        folder: Path,
        new_clips: list[VideoClip],
        strategy: str = "regroup",
    ) -> None:
        self.progress_bar.setVisible(False)

        norm_existing_folders = {os.path.normcase(str(p.resolve())) for p in self.source_folders}
        norm_new_folder = os.path.normcase(str(folder.resolve()))

        if new_clips:
            if norm_new_folder not in norm_existing_folders:
                self.source_folders.append(folder)
            self.all_clips.extend(new_clips)
            self.all_clips.sort(key=lambda c: (c.creation_dt, c.filename))

            if strategy in ("separate", "merge") and self.groups:
                min_dur = 3.0 if self.skip_short_cb.isChecked() else 0.0
                filtered_new = [c for c in new_clips if c.duration >= min_dur]
                self.groups = add_clips_to_groups(
                    self.groups,
                    filtered_new,
                    mode=self.grouping_mode,
                    min_clips_per_day=self.threshold_spin.value(),
                    folder_name=folder.name,
                    strategy=strategy,
                )
                self.refresh_sidebar()
                self.render_current_group()
                self.update_export_summary()
            else:
                self.rebuild_groups_from_filter()

        self._update_source_summary()
        self._set_controls_busy(False)

        if not new_clips:
            if not self.all_clips:
                self.refresh_sidebar()
                self.render_current_group()
                self.status_lbl.setText("No .MOV, .MP4, or .M4V video files found in that folder.")
            else:
                self.status_lbl.setText(
                    f"No new videos found in {folder.name} (duplicates or empty subfolders skipped)."
                )
            return

        pending_thumbs = [c for c in self.all_clips if not c.thumbs_loaded]
        if pending_thumbs:
            self._retire_thumb_worker()
            self.status_lbl.setText(
                f"Added {len(new_clips)} video{'s' if len(new_clips) != 1 else ''} "
                f"({len(self.all_clips)} total). Generating previews for {len(pending_thumbs)} new clips..."
            )
            self.thumb_worker = ThumbWorker(pending_thumbs)
            self.thumb_worker.thumb_ready.connect(self._on_thumb_ready)
            self.thumb_worker.finished.connect(self._on_thumb_worker_finished)
            self.thumb_worker.start()
        else:
            self.status_lbl.setText(
                f"Loaded {len(self.all_clips)} videos across {len(self.source_folders)} folder(s)."
            )

    def _on_thumb_worker_finished(self) -> None:
        if self.all_clips:
            self.status_lbl.setText(
                f"Loaded {len(self.all_clips)} videos across "
                f"{len(self.source_folders)} folder{'s' if len(self.source_folders) != 1 else ''}. "
                f"All previews ready."
            )

    def _on_thumb_ready(self, clip_path: str, thumb_paths: list) -> None:
        card = self.visible_cards.get(clip_path)
        if card is not None:
            try:
                card.update_thumbnails(thumb_paths, loaded=True)
            except RuntimeError:
                pass

    def on_strict_fps_changed(self) -> None:
        self.refresh_sidebar()
        self.render_current_group()
        self.update_export_summary()

    def on_grouping_controls_changed(self) -> None:
        new_idx = self.group_mode_combo.currentIndex()
        new_thresh = self.threshold_spin.value()

        if self.has_manual_edits and self.all_clips:
            reply = QMessageBox.question(
                self,
                "Reset Manual Edits?",
                "Changing the grouping mode or threshold will reset your manual group merges, "
                "renames, splits, and moved clips.\n\nContinue?",
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.group_mode_combo.blockSignals(True)
                self.threshold_spin.blockSignals(True)
                self.group_mode_combo.setCurrentIndex(self._last_grouping_idx)
                self.threshold_spin.setValue(self._last_threshold)
                self.group_mode_combo.blockSignals(False)
                self.threshold_spin.blockSignals(False)
                self.threshold_spin.setEnabled(self.grouping_mode != "by_day")
                return

        self._last_grouping_idx = new_idx
        self._last_threshold = new_thresh
        self.threshold_spin.setEnabled(self.grouping_mode != "by_day")
        self.rebuild_groups_from_filter()

    def rebuild_groups_from_filter(self) -> None:
        self.selected_clip_keys.clear()
        self.has_manual_edits = False
        if not self.all_clips:
            self.groups = []
            self.current_group_id = None
            self.refresh_sidebar()
            self.render_current_group()
            self.update_export_summary()
            return

        min_dur = 3.0 if self.skip_short_cb.isChecked() else 0.0
        filtered = [c for c in self.all_clips if c.duration >= min_dur]
        self.groups = build_groups(
            filtered,
            mode=self.grouping_mode,
            min_clips_per_day=self.threshold_spin.value(),
        )
        self.current_group_id = self.groups[0].group_id if self.groups else None
        self.refresh_sidebar()
        self.render_current_group()
        self.update_export_summary()

    def confirm_reset_groups(self) -> None:
        reply = QMessageBox.question(
            self,
            "Reset Groups",
            "Reset all manual edits and Misc items back to the active grouping mode?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.rebuild_groups_from_filter()

    # ---------------- Sidebar & Group Management ----------------

    def _get_group(self, group_id: Optional[str]) -> Optional[VideoGroup]:
        if not group_id:
            return None
        return next((g for g in self.groups if g.group_id == group_id), None)

    def _get_misc_group(self) -> VideoGroup:
        misc = next((g for g in self.groups if g.is_misc), None)
        if misc is None:
            misc = VideoGroup(group_id="misc", name="Misc", is_misc=True, clips=[])
            self.groups.append(misc)
        return misc

    def refresh_sidebar(self) -> None:
        if not self.all_clips and not self.groups:
            self.group_list.blockSignals(True)
            self.group_list.clear()
            self.group_list.blockSignals(False)
            self.current_group_id = None
            self._update_sidebar_buttons()
            return

        normal = [g for g in self.groups if not g.is_misc and g.clips]
        normal.sort(key=lambda g: min(c.creation_dt for c in g.clips))
        misc = self._get_misc_group()
        self.groups = normal + [misc]

        self.group_list.blockSignals(True)
        self.group_list.clear()

        select_row = 0
        for idx, grp in enumerate(self.groups):
            l_cnt, p_cnt = grp.count_by_orientation()
            tag = "⚡ Split" if grp.has_mismatches(self.strict_fps) else "✓ Clean"
            if not grp.clips:
                tag = "Empty"
            skip_prefix = "[SKIP] " if not grp.included else ""
            text = (
                f"{skip_prefix}{grp.display_name}\n"
                f"   {l_cnt}L · {p_cnt}P · {format_size(grp.total_size())} · {tag}"
            )
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, grp.group_id)
            self.group_list.addItem(item)
            if grp.group_id == self.current_group_id:
                select_row = idx

        if self.group_list.count() > 0:
            self.group_list.setCurrentRow(select_row)
            self.current_group_id = self.group_list.item(select_row).data(Qt.ItemDataRole.UserRole)
        self.group_list.blockSignals(False)
        self._update_sidebar_buttons()

    def _selected_groups(self) -> list[VideoGroup]:
        selected: list[VideoGroup] = []
        for item in self.group_list.selectedItems():
            gid = item.data(Qt.ItemDataRole.UserRole)
            grp = self._get_group(gid)
            if grp:
                selected.append(grp)
        return selected

    def _update_sidebar_buttons(self) -> None:
        sel = self._selected_groups()
        non_misc_sel = [g for g in sel if not g.is_misc]
        self.merge_days_btn.setEnabled(len(non_misc_sel) >= 2)
        self.rename_btn.setEnabled(len(sel) == 1)

        can_split = False
        if len(sel) == 1 and not sel[0].is_misc:
            distinct_days = {c.original_day for c in sel[0].clips}
            can_split = len(distinct_days) > 1
        self.split_day_btn.setEnabled(can_split)

    def on_group_selection_changed(self) -> None:
        self._update_sidebar_buttons()
        sel = self._selected_groups()
        if sel:
            if sel[0].group_id != self.current_group_id:
                self.selected_clip_keys.clear()
            self.current_group_id = sel[0].group_id
            self.render_current_group()

    def merge_selected_groups(self) -> None:
        sel = [g for g in self._selected_groups() if not g.is_misc]
        if len(sel) < 2:
            return

        dates = sorted({c.original_day for g in sel for c in g.clips})
        default_name = f"Trip_{dates[0]}_to_{dates[-1]}" if len(dates) > 1 else dates[0]
        name, ok = QInputDialog.getText(
            self,
            "Merge Selected Days",
            "Enter name for the merged group (e.g., Chennai_Trip):",
            text=default_name,
        )
        if not ok or not name.strip():
            return

        merged_clips: list[VideoClip] = []
        for g in sel:
            merged_clips.extend(g.clips)
        merged_clips.sort(key=lambda c: (c.creation_dt, c.filename))

        sel_ids = {g.group_id for g in sel}
        self.groups = [g for g in self.groups if g.group_id not in sel_ids]

        new_group = VideoGroup(
            group_id=f"merged_{uuid.uuid4().hex[:8]}",
            name=name.strip(),
            custom_name=True,
            clips=merged_clips,
        )
        self.groups.append(new_group)
        self.current_group_id = new_group.group_id
        self.selected_clip_keys.clear()
        self.has_manual_edits = True
        self.refresh_sidebar()
        self.render_current_group()
        self.update_export_summary()

    def rename_selected_group(self) -> None:
        sel = self._selected_groups()
        if len(sel) != 1:
            return
        grp = sel[0]
        name, ok = QInputDialog.getText(
            self,
            "Rename Group",
            "New group name (used as output file prefix):",
            text=grp.display_name,
        )
        if ok and name.strip():
            grp.name = name.strip()
            grp.custom_name = True
            self.has_manual_edits = True
            self.refresh_sidebar()
            self.render_current_group()
            self.update_export_summary()

    def split_group_by_day(self) -> None:
        sel = self._selected_groups()
        if len(sel) != 1 or sel[0].is_misc:
            return
        grp = sel[0]
        self.groups = [g for g in self.groups if g.group_id != grp.group_id]

        by_day: dict[str, list[VideoClip]] = {}
        for clip in grp.clips:
            by_day.setdefault(clip.original_day, []).append(clip)

        first_new_id = None
        for day, items in sorted(by_day.items()):
            existing = next((g for g in self.groups if not g.is_misc and g.name == day), None)
            if existing:
                existing.clips.extend(items)
                existing.clips.sort(key=lambda c: (c.creation_dt, c.filename))
                first_new_id = first_new_id or existing.group_id
            else:
                ng = VideoGroup(group_id=f"day_{day}_{uuid.uuid4().hex[:4]}", name=day, clips=items)
                self.groups.append(ng)
                first_new_id = first_new_id or ng.group_id

        self.current_group_id = first_new_id
        self.selected_clip_keys.clear()
        self.has_manual_edits = True
        self.refresh_sidebar()
        self.render_current_group()
        self.update_export_summary()

    # ---------------- Main Video / Sub-Group View & Batch Selection ----------------

    def on_group_include_toggled(self, checked: bool) -> None:
        grp = self._get_group(self.current_group_id)
        if grp:
            grp.included = checked
            self.refresh_sidebar()
            self.update_export_summary()

    def render_current_group(self) -> None:
        self.visible_cards.clear()
        grp = self._get_group(self.current_group_id)
        if not grp:
            self.selected_clip_keys.clear()
            self.group_title_lbl.setText("<h3>Add a source folder to begin</h3>")
            self.group_include_cb.setVisible(False)
            self.tabs.setTabText(0, "Landscape (0)")
            self.tabs.setTabText(1, "Portrait (0)")
            self.land_scroll.setWidget(QWidget())
            self.port_scroll.setWidget(QWidget())
            self._update_batch_bar()
            return

        valid_keys = {str(c.path) for c in grp.clips}
        self.selected_clip_keys.intersection_update(valid_keys)

        l_sgs = grp.get_subgroups("Landscape", self.strict_fps)
        p_sgs = grp.get_subgroups("Portrait", self.strict_fps)
        l_cnt, p_cnt = grp.count_by_orientation()

        self.group_title_lbl.setText(
            f"<h3>{grp.display_name}</h3>"
            f"<span style='color:#9ca3af;'>{len(grp.clips)} clips · {format_size(grp.total_size())}</span>"
        )
        self.group_include_cb.blockSignals(True)
        self.group_include_cb.setVisible(True)
        self.group_include_cb.setChecked(grp.included)
        self.group_include_cb.blockSignals(False)

        self.tabs.setTabText(0, f"Landscape ({l_cnt} clips · {len(l_sgs)} file{'s' if len(l_sgs) != 1 else ''})")
        self.tabs.setTabText(1, f"Portrait ({p_cnt} clips · {len(p_sgs)} file{'s' if len(p_sgs) != 1 else ''})")

        self.land_scroll.setWidget(self._build_orientation_widget(grp, "Landscape", l_sgs))
        self.port_scroll.setWidget(self._build_orientation_widget(grp, "Portrait", p_sgs))
        self._update_batch_bar()

    def _build_orientation_widget(
        self,
        grp: VideoGroup,
        orientation: str,
        subgroups: list[SubGroup],
    ) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(14)

        if not subgroups:
            empty = QLabel(f"No {orientation.lower()} videos in this group.")
            empty.setObjectName("mutedText")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(empty)
            layout.addStretch()
            return container

        has_split = len(subgroups) > 1
        if has_split:
            notice = QLabel(
                f"⚡ Auto-split into {len(subgroups)} lossless sub-groups so differing specs "
                f"(such as opposite 90° vs 270° rotation, resolution, HDR, or Slo-Mo) merge without upside-down clips or re-encoding."
            )
            notice.setWordWrap(True)
            notice.setStyleSheet(
                "background-color:#2f240f; border:1px solid #854d0e; color:#fde68a; "
                "padding:8px 10px; border-radius:6px;"
            )
            layout.addWidget(notice)

        for idx, sg in enumerate(subgroups):
            out_name = build_output_filename(grp, orientation, sg, len(subgroups), idx)
            frame = QFrame()
            frame.setObjectName("subgroupWarnFrame" if has_split and idx > 0 else "subgroupFrame")
            sg_layout = QVBoxLayout(frame)
            sg_layout.setContentsMargins(12, 10, 12, 10)
            sg_layout.setSpacing(8)

            # Sub-group header (2 clean rows so badges & counts never clip)
            hdr_top = QHBoxLayout()
            cb = QCheckBox(f"Output: {out_name}")
            cb.setStyleSheet("font-weight: 600; font-size: 13px;")
            cb.setChecked(sg.included)
            cb.toggled.connect(
                lambda checked, g=grp, o=orientation, s=sg.spec: self._toggle_subgroup(g, o, s, checked)
            )
            stats_lbl = QLabel(
                f"{len(sg.clips)} clip{'s' if len(sg.clips) != 1 else ''} · "
                f"{format_duration(sg.total_duration)} · {format_size(sg.total_size)}"
            )
            stats_lbl.setObjectName("mutedText")
            hdr_top.addWidget(cb, 1)
            hdr_top.addWidget(stats_lbl)
            sg_layout.addLayout(hdr_top)

            hdr_sub = QHBoxLayout()
            spec_badge = QLabel(sg.badge_label)
            spec_badge.setObjectName("badgeWarn" if has_split and idx > 0 else "badgeSpec")
            hdr_sub.addWidget(spec_badge)
            hdr_sub.addStretch()
            sg_layout.addLayout(hdr_sub)

            for clip in sg.clips:
                clip_key = str(clip.path)
                card = ClipCard(
                    clip,
                    is_in_misc=grp.is_misc,
                    is_selected=(clip_key in self.selected_clip_keys),
                )
                card.play_clicked.connect(self.play_clip)
                card.misc_clicked.connect(lambda c, g=grp: self.toggle_misc_clip(c, g))
                card.move_clicked.connect(lambda c, g=grp: self.move_clip_dialog(c, g))
                card.selection_changed.connect(self._on_clip_selection_changed)
                self.visible_cards[clip_key] = card
                sg_layout.addWidget(card)

            layout.addWidget(frame)

        layout.addStretch()
        return container

    def _toggle_subgroup(self, grp: VideoGroup, orientation: str, spec, checked: bool) -> None:
        key = (orientation, spec)
        if checked:
            grp.excluded_subgroups.discard(key)
        else:
            grp.excluded_subgroups.add(key)
        self.update_export_summary()

    def _on_clip_selection_changed(self, clip: VideoClip, checked: bool) -> None:
        key = str(clip.path)
        if checked:
            self.selected_clip_keys.add(key)
        else:
            self.selected_clip_keys.discard(key)
        self._update_batch_bar()

    def _update_batch_bar(self) -> None:
        grp = self._get_group(self.current_group_id)
        if not grp:
            self.select_all_tab_btn.setEnabled(False)
            self.clear_sel_btn.setEnabled(False)
            self.batch_move_btn.setEnabled(False)
            self.batch_misc_btn.setEnabled(False)
            self.batch_count_lbl.setText("0 selected")
            return

        orientation = "Landscape" if self.tabs.currentIndex() == 0 else "Portrait"
        tab_has_clips = any(c.orientation == orientation for c in grp.clips)
        n_sel = len(self.selected_clip_keys)

        self.select_all_tab_btn.setEnabled(tab_has_clips)
        self.clear_sel_btn.setEnabled(n_sel > 0)
        self.batch_move_btn.setEnabled(n_sel > 0)
        self.batch_misc_btn.setEnabled(n_sel > 0 and not grp.is_misc)
        self.batch_count_lbl.setText(f"{n_sel} selected")

    def select_all_in_current_tab(self) -> None:
        grp = self._get_group(self.current_group_id)
        if not grp:
            return
        orientation = "Landscape" if self.tabs.currentIndex() == 0 else "Portrait"
        for clip in grp.clips:
            if clip.orientation == orientation:
                key = str(clip.path)
                self.selected_clip_keys.add(key)
                card = self.visible_cards.get(key)
                if card is not None:
                    card.select_cb.blockSignals(True)
                    card.select_cb.setChecked(True)
                    card.select_cb.blockSignals(False)
        self._update_batch_bar()

    def clear_clip_selection(self) -> None:
        self.selected_clip_keys.clear()
        for card in self.visible_cards.values():
            card.select_cb.blockSignals(True)
            card.select_cb.setChecked(False)
            card.select_cb.blockSignals(False)
        self._update_batch_bar()

    # ---------------- Per-Clip & Batch Move Actions ----------------

    def play_clip(self, clip: VideoClip) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(clip.path.resolve())))

    def _choose_destination_group(
        self, current_group: VideoGroup, prompt_text: str
    ) -> Optional[VideoGroup]:
        targets = [g for g in self.groups if g.group_id != current_group.group_id]
        labels = [g.display_name for g in targets] + ["+ Create New Group..."]

        choice, ok = QInputDialog.getItem(
            self,
            "Move Videos to Group",
            prompt_text,
            labels,
            0,
            False,
        )
        if not ok:
            return None

        if choice == "+ Create New Group...":
            new_name, ok2 = QInputDialog.getText(self, "New Group", "Enter group name:")
            if not ok2 or not new_name.strip():
                return None
            dest = VideoGroup(
                group_id=f"custom_{uuid.uuid4().hex[:8]}",
                name=new_name.strip(),
                custom_name=True,
                clips=[],
            )
            self.groups.append(dest)
            return dest

        return targets[labels.index(choice)]

    def _move_clips(
        self,
        clips_to_move: list[VideoClip],
        source_group: VideoGroup,
        dest_group: VideoGroup,
    ) -> None:
        if not clips_to_move or source_group.group_id == dest_group.group_id:
            return
        move_keys = {str(c.path) for c in clips_to_move}
        source_group.clips = [c for c in source_group.clips if str(c.path) not in move_keys]
        existing_dest_keys = {str(c.path) for c in dest_group.clips}
        for clip in clips_to_move:
            if str(clip.path) not in existing_dest_keys:
                dest_group.clips.append(clip)
                existing_dest_keys.add(str(clip.path))
        dest_group.clips.sort(key=lambda c: (c.creation_dt, c.filename))

        self.selected_clip_keys.clear()
        self.has_manual_edits = True
        self.refresh_sidebar()
        self.render_current_group()
        self.update_export_summary()

    def toggle_misc_clip(self, clip: VideoClip, current_group: VideoGroup) -> None:
        if current_group.is_misc:
            ym = clip.original_day[:7]
            target = next(
                (g for g in self.groups if not g.is_misc and g.name == clip.original_day),
                None,
            )
            if target is None:
                target = next(
                    (g for g in self.groups if not g.is_misc and g.group_id == f"month_misc_{ym}"),
                    None,
                )
            if target is None:
                target = VideoGroup(
                    group_id=f"day_{clip.original_day}_{uuid.uuid4().hex[:4]}",
                    name=clip.original_day,
                    clips=[],
                )
                self.groups.append(target)
            self._move_clips([clip], current_group, target)
        else:
            misc = self._get_misc_group()
            self._move_clips([clip], current_group, misc)

    def move_clip_dialog(self, clip: VideoClip, current_group: VideoGroup) -> None:
        dest = self._choose_destination_group(current_group, f"Move {clip.filename} to:")
        if dest is not None:
            self._move_clips([clip], current_group, dest)

    def move_selected_to_group(self) -> None:
        grp = self._get_group(self.current_group_id)
        if not grp:
            return
        selected = [c for c in grp.clips if str(c.path) in self.selected_clip_keys]
        if not selected:
            return
        dest = self._choose_destination_group(
            grp,
            f"Move {len(selected)} selected clip{'s' if len(selected) != 1 else ''} to:",
        )
        if dest is not None:
            self._move_clips(selected, grp, dest)

    def send_selected_to_misc(self) -> None:
        grp = self._get_group(self.current_group_id)
        if not grp or grp.is_misc:
            return
        selected = [c for c in grp.clips if str(c.path) in self.selected_clip_keys]
        if not selected:
            return
        misc = self._get_misc_group()
        self._move_clips(selected, grp, misc)

    # ---------------- Export Planning & Execution ----------------

    def _collect_export_jobs(self, out_dir: Optional[Path]) -> list[tuple[SubGroup, Path]]:
        jobs: list[tuple[SubGroup, Path]] = []
        base_dir = out_dir or Path(".")
        seen_names: dict[str, int] = {}

        for grp in self.groups:
            if not grp.included or not grp.clips:
                continue
            for orientation in ("Landscape", "Portrait"):
                sgs = grp.get_subgroups(orientation, self.strict_fps)
                for idx, sg in enumerate(sgs):
                    if not sg.included or not sg.clips:
                        continue
                    fname = build_output_filename(grp, orientation, sg, len(sgs), idx)
                    if fname in seen_names:
                        seen_names[fname] += 1
                        stem = Path(fname).stem
                        ext = Path(fname).suffix
                        fname = f"{stem}_{seen_names[fname]}{ext}"
                    else:
                        seen_names[fname] = 1
                    jobs.append((sg, base_dir / fname))
        return jobs

    def update_export_summary(self) -> None:
        jobs = self._collect_export_jobs(self.output_dir)
        total_bytes = sum(sg.total_size for sg, _ in jobs)
        self.export_btn.setEnabled(len(jobs) > 0)

        if not jobs:
            self.plan_lbl.setText("")
            return

        disk_note = ""
        if self.output_dir and self.output_dir.exists():
            free = shutil.disk_usage(self.output_dir).free
            warn = " ⚠ LOW SPACE" if free < total_bytes * 1.05 else ""
            disk_note = f"  (Free: {format_size(free)}{warn})"

        self.plan_lbl.setText(
            f"Export Plan: {len(jobs)} lossless file{'s' if len(jobs) != 1 else ''} · "
            f"~{format_size(total_bytes)}{disk_note}"
        )

    def start_export(self) -> None:
        if not self.output_dir:
            self.choose_output_folder()
            if not self.output_dir:
                return

        if any(self.output_dir.resolve() == f.resolve() for f in self.source_folders):
            reply = QMessageBox.warning(
                self,
                "Same Folder Selected",
                "Output folder is the same as one of your Source folders. "
                "Originals will not be modified, but choosing a separate output folder is cleaner.\n\nContinue anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        jobs = self._collect_export_jobs(self.output_dir)
        if not jobs:
            return

        total_bytes = sum(sg.total_size for sg, _ in jobs)
        free_bytes = shutil.disk_usage(self.output_dir).free
        if free_bytes < total_bytes * 1.02:
            QMessageBox.critical(
                self,
                "Insufficient Disk Space",
                f"Estimated output requires {format_size(total_bytes)}, "
                f"but only {format_size(free_bytes)} is free on the target drive.",
            )
            return

        self._set_controls_busy(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, len(jobs))
        self.progress_bar.setValue(0)

        self.export_worker = ExportWorker(jobs)
        self.export_worker.progress.connect(self._on_export_progress)
        self.export_worker.finished_export.connect(self._on_export_finished)
        self.export_worker.start()

    def _on_export_progress(self, current: int, total: int, msg: str) -> None:
        self.progress_bar.setValue(current - 1)
        self.status_lbl.setText(f"[{current}/{total}] {msg}")

    def _on_export_finished(self, results: list[ExportResult]) -> None:
        self.progress_bar.setValue(self.progress_bar.maximum())
        self.progress_bar.setVisible(False)
        self._set_controls_busy(False)

        ok_count = sum(1 for r in results if r.success)
        self.status_lbl.setText(f"Export complete: {ok_count}/{len(results)} files succeeded.")
        self.update_export_summary()
        self._show_export_report(results)

    def closeEvent(self, event) -> None:
        self._retire_thumb_worker()
        for worker in list(self._retiring_thumb_workers):
            if worker.isRunning():
                worker.wait(1500)
        super().closeEvent(event)

    def _show_export_report(self, results: list[ExportResult]) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Lossless Export Report")
        dlg.resize(740, 440)
        layout = QVBoxLayout(dlg)

        lines: list[str] = []
        for r in results:
            icon = "✅" if r.success else "❌"
            dur_info = (
                f"expected {format_duration(r.expected_duration)} / actual {format_duration(r.actual_duration)}"
                if r.actual_duration is not None
                else f"expected {format_duration(r.expected_duration)}"
            )
            lines.append(
                f"{icon} {r.output_path.name}  ({r.clip_count} clips, {dur_info})\n"
                f"    {r.message}\n"
            )

        report = QTextEdit()
        report.setReadOnly(True)
        report.setPlainText("\n".join(lines))
        layout.addWidget(report)

        btn_row = QHBoxLayout()
        open_btn = QPushButton("Open Output Folder")
        open_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output_dir.resolve())))
        )
        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(dlg.accept)
        btn_row.addWidget(open_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_box)
        layout.addLayout(btn_row)

        dlg.exec()


def main() -> None:
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()