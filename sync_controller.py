"""
SyncController — wires together VideoPanel, PitchPanel,
VelocitySparkline, and TimelineWidget via Qt signals.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QObject

from data_manager import DataManager
from pitch_panel import PitchPanel
from timeline_widget import TimelineWidget
from velocity_sparkline import VelocitySparkline
from video_panel import VideoPanel


class SyncController(QObject):
    def __init__(
        self,
        data_manager: DataManager,
        video_panel: VideoPanel,
        pitch_panel: PitchPanel,
        sparkline: VelocitySparkline,
        timeline: TimelineWidget,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)

        self._dm       = data_manager
        self._video    = video_panel
        self._pitch    = pitch_panel
        self._sparkline = sparkline
        self._timeline = timeline

        self._last_seg_idx: int = -1
        self._last_frame:   int = -1

        # Video → everything else
        self._video.frame_changed.connect(self._on_frame_changed)

        # Timeline → video (seeking)
        self._timeline.seek_requested.connect(self._video.seek_to_frame)

        # Timeline → data (boundary edits)
        self._timeline.boundary_changed.connect(self._on_boundary_changed)

        # Timeline → pitch (segment selection)
        self._timeline.segment_selected.connect(self._on_segment_selected)


    # ------------------------------------------------------------------
    # Slot: new frame from video timer
    # ------------------------------------------------------------------

    def _on_frame_changed(self, frame: int) -> None:
        if self._dm.df is None:
            return
        # Skip when the video is paused and the frame hasn't moved
        if frame == self._last_frame:
            return
        self._last_frame = frame

        # Pitch dot + current-segment trajectory
        px, py   = self._dm.get_position_at_frame(frame)
        seg_idx  = self._dm.segment_at_frame(frame)

        if seg_idx != self._last_seg_idx:
            self._last_seg_idx = seg_idx
            if seg_idx >= 0:
                self._timeline.select_segment(seg_idx)

        seg_x, seg_y = (
            self._dm.get_trajectory_for_segment(seg_idx)
            if seg_idx >= 0
            else (np.array([]), np.array([]))
        )
        color = (
            self._dm.segments[seg_idx].color
            if 0 <= seg_idx < len(self._dm.segments)
            else "#AAAAAA"
        )

        self._pitch.update_frame(frame, px, py, seg_x, seg_y, color)
        self._timeline.update_playhead(frame)
        self._sparkline.update_cursor(frame)

    # ------------------------------------------------------------------
    # Slot: boundary drag committed
    # ------------------------------------------------------------------

    def _on_boundary_changed(self, seg_idx: int, side: str, new_frame: int) -> None:
        self._dm.update_segment_boundary(seg_idx, side, new_frame)
        self._refresh_after_edit()

    # ------------------------------------------------------------------
    # Slot: segment clicked in timeline
    # ------------------------------------------------------------------

    def _on_segment_selected(self, seg_idx: int) -> None:
        if seg_idx < 0 or seg_idx >= len(self._dm.segments):
            return
        seg_x, seg_y = self._dm.get_trajectory_for_segment(seg_idx)
        color = self._dm.segments[seg_idx].color
        self._pitch.highlight_segment(seg_x, seg_y, color)

    # ------------------------------------------------------------------
    # Refresh visuals after a data edit
    # ------------------------------------------------------------------

    def _refresh_after_edit(self) -> None:
        self._timeline.set_segments(
            self._dm.segments,
            self._dm.first_frame,
            self._dm.last_frame,
        )
        self._sparkline.set_data(
            *self._dm.get_velocity_series(),
            self._dm.segments,
        )

    # ------------------------------------------------------------------
    # Called once after a new player file is loaded
    # ------------------------------------------------------------------

    def on_data_loaded(self) -> None:
        """Populate all panels after a fresh CSV load."""
        frames, velocities = self._dm.get_velocity_series()

        # Full trajectory (grey background on pitch)
        valid = np.isfinite(self._dm._x) & np.isfinite(self._dm._y)
        self._pitch.set_full_trajectory(self._dm._x, self._dm._y)

        # Sparkline
        self._sparkline.set_data(frames, velocities, self._dm.segments)

        # Timeline
        self._timeline.set_segments(
            self._dm.segments,
            self._dm.first_frame,
            self._dm.last_frame,
        )

        # Seek video to first tracked frame
        first_tracked = int(frames[np.isfinite(self._dm._x)][0]) if valid.any() else 0
        self._video.seek_to_frame(first_tracked)
