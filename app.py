"""
Movement Annotation App — main window entry point.

Usage:
    cd movement-annotation-app
    python app.py
"""

from __future__ import annotations

import copy
import os
import re
import sys

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from annotation_timeline import AnnotationTimeline
from config import FPS, MATCHES, OFFSETS_FILE, VIDEO_DIR
from data_manager import DataManager
from pitch_panel import PitchPanel
from sync_controller import SyncController
from timeline_widget import TimelineWidget
from velocity_sparkline import VelocitySparkline
from video_panel import VideoPanel


def _load_offsets(path: str) -> dict:
    """Parse the video-offset file line by line (tolerates missing/extra quotes).

    Expected structure (each match block looks roughly like):
        J03WMX': {
            firstHalf' : '00:02:52
            'secondHalf' : '01:08:22',
        },
    """
    if not os.path.exists(path):
        return {}

    # Match-ID: 6+ uppercase alphanumeric chars (no 'Half' on the same line)
    id_re   = re.compile(r"\b([A-Z][A-Z0-9]{5,})\b")
    # Half entry: 'firstHalf' or 'secondHalf' followed by a hh:mm:ss timestamp
    half_re = re.compile(r"(firstHalf|secondHalf)[^0-9]*(\d{1,2}:\d{2}:\d{2})")

    result: dict = {}
    current: str | None = None

    with open(path) as f:
        for line in f:
            half_m = half_re.search(line)
            if half_m:
                if current is not None:
                    result[current][half_m.group(1)] = half_m.group(2)
                continue
            id_m = id_re.search(line)
            if id_m:
                current = id_m.group(1)
                result.setdefault(current, {})

    return result


def _offset_to_frames(time_str: str) -> int:
    """Convert 'hh:mm:ss' video timestamp to a negative frame offset.

    The returned value is used as ``offset_frames`` in VideoPanel:
        video_ms = (tracking_frame - offset_frames) * 1000 / FPS

    So for tracking frame 0 to map to ``video_ms``:
        offset_frames = -int(video_ms * FPS / 1000)
    """
    parts = str(time_str).strip().split(":")
    try:
        h, m, s = int(parts[0]), int(parts[1]), int(parts[2])
    except (IndexError, ValueError):
        return 0
    video_ms = (h * 3600 + m * 60 + s) * 1000
    return -int(video_ms * FPS / 1000)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Movement Annotation App")
        self.resize(1400, 900)

        self._dm            = DataManager()
        self._sync: SyncController | None = None
        self._original_df: pd.DataFrame | None = None  # for change-count diff
        self._offsets: dict = _load_offsets(OFFSETS_FILE)

        self._build_ui()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(4)

        # ── Top bar: match + player selectors ─────────────────────────
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        top_bar.addWidget(QLabel("Match:", self))
        self._match_combo = QComboBox(self)
        self._match_combo.addItems(self._dm.available_matches() or list(MATCHES.keys()))
        self._match_combo.currentTextChanged.connect(self._on_match_changed)
        top_bar.addWidget(self._match_combo)

        top_bar.addWidget(QLabel("Player:", self))
        self._player_combo = QComboBox(self)
        self._player_combo.setMinimumWidth(260)
        self._player_combo.currentTextChanged.connect(self._on_player_changed)
        top_bar.addWidget(self._player_combo)

        top_bar.addWidget(QLabel("Half:", self))
        self._half_combo = QComboBox(self)
        self._half_combo.addItems(["firstHalf", "secondHalf"])
        top_bar.addWidget(self._half_combo)

        btn_load = QPushButton("Load", self)
        btn_load.setFixedWidth(80)
        btn_load.clicked.connect(self._on_load)
        top_bar.addWidget(btn_load)

        btn_new_movement = QPushButton("New Movement", self)
        btn_new_movement.setFixedWidth(110)
        btn_new_movement.setToolTip("Stamp a tag at the current frame on the manual timeline")
        btn_new_movement.clicked.connect(self._on_new_movement)
        top_bar.addWidget(btn_new_movement)

        top_bar.addStretch()

        btn_save = QPushButton("Save", self)
        btn_save.setFixedWidth(80)
        btn_save.clicked.connect(self._on_save)
        top_bar.addWidget(btn_save)

        btn_reset = QPushButton("Reset", self)
        btn_reset.setFixedWidth(80)
        btn_reset.setToolTip("Reload the CSV and discard all edits")
        btn_reset.clicked.connect(self._on_reset)
        top_bar.addWidget(btn_reset)

        root.addLayout(top_bar)

        # ── Vertical splitter 70/30: top = video+pitch, bottom = timelines ──
        v_splitter = QSplitter(Qt.Orientation.Vertical, self)
        v_splitter.setStretchFactor(0, 7)
        v_splitter.setStretchFactor(1, 3)

        # ── Top pane: video (left) + pitch (right) ─────────────────────
        self._video_panel = VideoPanel(self)
        self._pitch_panel = PitchPanel(self)

        h_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        h_splitter.addWidget(self._video_panel)
        h_splitter.addWidget(self._pitch_panel)
        h_splitter.setStretchFactor(0, 3)
        h_splitter.setStretchFactor(1, 2)
        v_splitter.addWidget(h_splitter)

        # ── Bottom pane: visibility row + sparkline + timelines ────────
        bottom = QWidget(self)
        bottom_layout = QVBoxLayout(bottom)
        bottom_layout.setContentsMargins(0, 2, 0, 2)
        bottom_layout.setSpacing(2)

        # Create bottom-pane widgets first so checkbox connections can reference them
        self._sparkline     = VelocitySparkline(self)
        self._timeline      = TimelineWidget(self)
        self._annotation_tl = AnnotationTimeline(self)
        self._seg_info      = QLabel("No segment selected", self)
        self._seg_info.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Visibility checkboxes
        vis_row = QHBoxLayout()
        vis_row.setSpacing(14)

        self._chk_segtl = QCheckBox("Segmentation timeline", self)
        self._chk_segtl.setChecked(True)
        self._chk_segtl.toggled.connect(lambda v: self._timeline.setVisible(v))
        vis_row.addWidget(self._chk_segtl)

        self._chk_bands = QCheckBox("Velocity bands", self)
        self._chk_bands.setChecked(True)
        self._chk_bands.toggled.connect(self._sparkline.set_bands_visible)
        vis_row.addWidget(self._chk_bands)

        self._chk_mantl = QCheckBox("Manual timeline", self)
        self._chk_mantl.setChecked(True)
        self._chk_mantl.toggled.connect(lambda v: self._annotation_tl.setVisible(v))
        vis_row.addWidget(self._chk_mantl)

        vis_row.addStretch()
        bottom_layout.addLayout(vis_row)

        # Timeline splitter — redistributes space when any strip is hidden
        tl_splitter = QSplitter(Qt.Orientation.Vertical, self)
        tl_splitter.addWidget(self._sparkline)
        tl_splitter.addWidget(self._timeline)
        tl_splitter.addWidget(self._annotation_tl)
        tl_splitter.setSizes([120, 62, 80])
        bottom_layout.addWidget(tl_splitter, stretch=1)
        bottom_layout.addWidget(self._seg_info)

        v_splitter.addWidget(bottom)
        v_splitter.setSizes([630, 270])

        root.addWidget(v_splitter, stretch=1)

        # ── One-time cross-widget connections ──────────────────────────
        self._timeline.segment_selected.connect(self._on_segment_selected)

        # Zoom sync: every widget's visible_range_changed → the other two's set_xlim
        self._timeline.visible_range_changed.connect(self._sparkline.set_xlim)
        self._timeline.visible_range_changed.connect(self._annotation_tl.set_xlim)
        self._sparkline.visible_range_changed.connect(self._timeline.set_xlim)
        self._sparkline.visible_range_changed.connect(self._annotation_tl.set_xlim)
        self._annotation_tl.visible_range_changed.connect(self._timeline.set_xlim)
        self._annotation_tl.visible_range_changed.connect(self._sparkline.set_xlim)

        self._sparkline.seek_requested.connect(self._video_panel.seek_to_frame)
        self._video_panel.frame_changed.connect(self._annotation_tl.update_cursor)
        self._annotation_tl.seek_requested.connect(self._video_panel.seek_to_frame)

        # Status bar
        self.setStatusBar(QStatusBar(self))

        # Populate player combo for the initial match
        self._on_match_changed(self._match_combo.currentText())

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _on_match_changed(self, match_id: str) -> None:
        self._player_combo.blockSignals(True)
        self._player_combo.clear()
        players = self._dm.available_players(match_id)
        self._player_combo.addItems(players)
        self._player_combo.blockSignals(False)
        # Refresh half options for the (now first) player
        self._on_player_changed(self._player_combo.currentText())

    def _on_player_changed(self, player_file: str) -> None:
        match_id = self._match_combo.currentText()
        if not match_id or not player_file:
            return
        halves = self._dm.available_halves(match_id, player_file)
        current = self._half_combo.currentText()
        self._half_combo.blockSignals(True)
        self._half_combo.clear()
        self._half_combo.addItems(halves)
        # Preserve selection if the half is still available
        if current in halves:
            self._half_combo.setCurrentText(current)
        self._half_combo.blockSignals(False)

    def _on_load(self) -> None:
        match_id    = self._match_combo.currentText()
        player_file = self._player_combo.currentText()
        half        = self._half_combo.currentText()
        if not match_id or not player_file:
            self.statusBar().showMessage("Select a match and player first.", 3000)
            return

        # Load data filtered to the selected half
        self._dm.load(match_id, player_file, half)
        self._original_df = self._dm.df.copy()

        # Resolve video path and compute half-specific offset from JSON
        meta       = MATCHES.get(match_id, {})
        video_file = meta.get("video", "")
        video_path = os.path.join(VIDEO_DIR, video_file)

        match_offsets = self._offsets.get(match_id, {})
        time_str = match_offsets.get(half, "00:00:00")
        offset = _offset_to_frames(time_str)

        # Wire up sync controller (recreate on each load)
        self._sync = SyncController(
            data_manager = self._dm,
            video_panel  = self._video_panel,
            pitch_panel  = self._pitch_panel,
            sparkline    = self._sparkline,
            timeline     = self._timeline,
            parent       = self,
        )

        if os.path.exists(video_path):
            self._video_panel.load_video(video_path, offset_frames=offset)
        else:
            self.statusBar().showMessage(
                f"Video not found: {video_path}  —  tracking data loaded, no video.", 6000
            )

        self._sync.on_data_loaded()

        # Reset annotation timeline for the new data range
        self._annotation_tl.set_range(self._dm.first_frame, self._dm.last_frame)

        self.statusBar().showMessage(
            f"Loaded {player_file} ({half})  —  {len(self._dm.segments)} segments", 4000
        )

    def _on_save(self) -> None:
        if self._dm.df is None:
            self.statusBar().showMessage("Nothing to save — load a player first.", 3000)
            return

        try:
            out_path = self._dm.save()
            n_changed = (
                self._dm.count_modified_segments(self._original_df)
                if self._original_df is not None
                else 0
            )
            msg = f"Saved → {out_path}   ({n_changed} rows changed)"

            if self._dm.manual_tags:
                manual_path = self._dm.save_manual()
                msg += f"\nManual → {manual_path}"

            self.statusBar().showMessage(msg, 6000)
        except Exception as exc:
            QMessageBox.critical(self, "Save failed", str(exc))

    def _on_reset(self) -> None:
        if self._dm.df is None:
            return
        reply = QMessageBox.question(
            self, "Reset", "Discard all edits and reload from file?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._on_load()

    def _on_new_movement(self) -> None:
        if self._dm.df is None:
            self.statusBar().showMessage("Load a player first.", 3000)
            return
        frame = self._video_panel.current_frame()
        self._dm.add_manual_tag(frame)
        self._annotation_tl.add_tag(frame)
        self.statusBar().showMessage(f"Manual tag added at frame {frame}", 3000)

    def _on_segment_selected(self, seg_idx: int) -> None:
        if seg_idx < 0 or seg_idx >= len(self._dm.segments):
            self._seg_info.setText("No segment selected")
            return
        seg = self._dm.segments[seg_idx]
        duration_s = seg.duration_frames / FPS
        self._seg_info.setText(
            f"Segment #{seg.movement_id}  |  {seg.speed_category}  |  "
            f"Frames {seg.start_frame}–{seg.end_frame}  |  {duration_s:.2f} s"
        )


# -----------------------------------------------------------------------
# Entry point
# -----------------------------------------------------------------------

def main() -> None:
    # Add the app directory to sys.path so relative imports work when
    # running from the project root.
    app_dir = os.path.dirname(os.path.abspath(__file__))
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    # Dark palette
    from PySide6.QtGui import QColor, QPalette
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window,          QColor(40,  40,  40))
    palette.setColor(QPalette.ColorRole.WindowText,      QColor(220, 220, 220))
    palette.setColor(QPalette.ColorRole.Base,            QColor(30,  30,  30))
    palette.setColor(QPalette.ColorRole.AlternateBase,   QColor(50,  50,  50))
    palette.setColor(QPalette.ColorRole.Text,            QColor(220, 220, 220))
    palette.setColor(QPalette.ColorRole.Button,          QColor(60,  60,  60))
    palette.setColor(QPalette.ColorRole.ButtonText,      QColor(220, 220, 220))
    palette.setColor(QPalette.ColorRole.Highlight,       QColor(42,  130, 218))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
    app.setPalette(palette)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
