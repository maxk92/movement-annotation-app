"""
VelocitySparkline — a thin horizontal matplotlib canvas showing the
player's full velocity signal with per-segment colour bands and a
moving cursor for the current frame.

Uses matplotlib blitting so only the cursor line is redrawn on each
timer tick, not the entire figure with all segment spans.
"""

from __future__ import annotations

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from config import CATEGORY_COLORS


class VelocitySparkline(QWidget):
    visible_range_changed = Signal(int, int)
    seek_requested        = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(50)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        fig = Figure(figsize=(10, 0.8), tight_layout={"pad": 0.2})
        fig.patch.set_facecolor("#1e1e1e")
        self._canvas = FigureCanvasQTAgg(fig)
        self._ax = fig.add_subplot(111)
        self._ax.set_facecolor("#2a2a2a")
        self._ax.tick_params(colors="grey", labelsize=7)
        for spine in self._ax.spines.values():
            spine.set_color("#444444")

        # Static artists (part of the background)
        (self._vel_line,) = self._ax.plot([], [], color="#88BBFF", lw=0.8, zorder=3)
        self._band_artists: list = []

        # Animated artist — only this is redrawn each tick
        self._cursor = self._ax.axvline(x=0, color="yellow", lw=1.2, zorder=4,
                                         animated=True)

        # Data range for zoom clamping
        self._data_first: int = 0
        self._data_last:  int = 1

        # Blit cache
        self._bg = None
        # Pan state (middle-mouse drag)
        self._pan_start_px:   float | None = None
        self._pan_start_xlim: tuple | None = None

        self._canvas.mpl_connect("draw_event",          self._on_draw)
        self._canvas.mpl_connect("resize_event",        self._on_resize)
        self._canvas.mpl_connect("scroll_event",        self._on_scroll)
        self._canvas.mpl_connect("button_press_event",  self._on_press)
        self._canvas.mpl_connect("motion_notify_event", self._on_motion)
        self._canvas.mpl_connect("button_release_event",self._on_release)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas)

    # ------------------------------------------------------------------
    # Blit cache management
    # ------------------------------------------------------------------

    def _on_draw(self, _event) -> None:
        self._bg = self._canvas.copy_from_bbox(self._ax.bbox)

    def _on_resize(self, _event) -> None:
        self._bg = None

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------

    def set_data(
        self,
        frames: np.ndarray,
        velocities: np.ndarray,
        segments: list,
    ) -> None:
        ax = self._ax

        # Remove previous segment bands
        for artist in self._band_artists:
            artist.remove()
        self._band_artists.clear()

        valid = np.isfinite(velocities) & (velocities > 0)
        self._vel_line.set_data(frames[valid], velocities[valid])

        for seg in segments:
            color = CATEGORY_COLORS.get(seg.speed_category, CATEGORY_COLORS["unknown"])
            span = ax.axvspan(
                seg.start_frame, seg.end_frame,
                ymin=0, ymax=0.15,
                color=color, alpha=0.7, zorder=2,
            )
            self._band_artists.append(span)

        v_max = float(np.nanmax(velocities[valid])) if valid.any() else 30.0
        self._data_first = int(frames[0])
        self._data_last  = int(frames[-1])
        ax.set_xlim(frames[0], frames[-1])
        ax.set_ylim(0, max(v_max * 1.05, 5))
        ax.set_ylabel("km/h", fontsize=6, color="grey")

        # Full redraw to cache the background (bands + velocity line, no cursor)
        self._canvas.draw()

    def set_bands_visible(self, visible: bool) -> None:
        for artist in self._band_artists:
            artist.set_visible(visible)
        self._bg = None
        self._canvas.draw_idle()

    def set_xlim(self, first_frame: int, last_frame: int) -> None:
        """Sync the visible x-range (no signal emitted — avoids feedback loops)."""
        if first_frame >= last_frame:
            return
        self._ax.set_xlim(first_frame, last_frame)
        self._bg = None
        self._canvas.draw_idle()

    # ------------------------------------------------------------------
    # Click-to-seek
    # ------------------------------------------------------------------

    def _on_press(self, event) -> None:
        if event.inaxes is not self._ax:
            return
        if event.button == 2:
            self._pan_start_px   = event.x
            self._pan_start_xlim = self._ax.get_xlim()
        elif event.button == 1:
            self.seek_requested.emit(int(round(event.xdata)))

    def _on_motion(self, event) -> None:
        if self._pan_start_px is None or event.inaxes is not self._ax:
            return
        xlim = self._pan_start_xlim
        span = xlim[1] - xlim[0]
        w_px = self._ax.get_window_extent().width
        if w_px <= 0:
            return
        dx   = -(event.x - self._pan_start_px) * span / w_px
        left = max(float(self._data_first), xlim[0] + dx)
        left = min(left, float(self._data_last) - span)
        right = left + span
        self._ax.set_xlim(left, right)
        self._bg = None
        self._canvas.draw_idle()
        self.visible_range_changed.emit(int(left), int(right))

    def _on_release(self, event) -> None:
        if event.button == 2:
            self._pan_start_px   = None
            self._pan_start_xlim = None

    # ------------------------------------------------------------------
    # Scroll-wheel zoom — emits visible_range_changed to sync siblings
    # ------------------------------------------------------------------

    def _on_scroll(self, event) -> None:
        if event.inaxes is not self._ax:
            return
        factor = 1.15 if event.step > 0 else 1 / 1.15
        left, right = self._ax.get_xlim()
        anchor = event.xdata if event.xdata is not None else (left + right) / 2
        half_span = (right - left) / 2
        new_left  = max(float(self._data_first), anchor - half_span / factor)
        new_right = min(float(self._data_last),  anchor + half_span / factor)
        if new_right <= new_left:
            return
        self._ax.set_xlim(new_left, new_right)
        self._bg = None
        self._canvas.draw_idle()
        self.visible_range_changed.emit(int(new_left), int(new_right))

    # ------------------------------------------------------------------
    # Real-time update — only blits the cursor line
    # ------------------------------------------------------------------

    def update_cursor(self, frame: int) -> None:
        self._cursor.set_xdata([frame, frame])
        if self._bg is not None:
            self._canvas.restore_region(self._bg)
            self._ax.draw_artist(self._cursor)
            self._canvas.blit(self._ax.bbox)
        else:
            self._canvas.draw_idle()
