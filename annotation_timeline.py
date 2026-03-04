"""
AnnotationTimeline — a thin matplotlib strip for manual movement tagging.

Gold axvlines mark tag positions; red axvline is the playhead (blitted).
Click anywhere on the strip to seek the video to that frame.
Scroll-wheel zooms in/out and syncs to sibling timeline widgets.
"""

from __future__ import annotations

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget


class AnnotationTimeline(QWidget):
    seek_requested        = Signal(int)
    visible_range_changed = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(35)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        fig = Figure(figsize=(10, 0.5), tight_layout={"pad": 0.2})
        fig.patch.set_facecolor("#1e1e1e")
        self._canvas = FigureCanvasQTAgg(fig)
        self._ax = fig.add_subplot(111)
        self._ax.set_facecolor("#2a2a2a")
        self._ax.tick_params(colors="grey", labelsize=7)
        self._ax.set_yticks([])
        for spine in self._ax.spines.values():
            spine.set_color("#444444")

        # Animated playhead (blitted)
        self._cursor = self._ax.axvline(x=0, color="red", lw=1.2, zorder=4,
                                         animated=True)

        # Tag lines (static, part of blit background)
        self._tag_lines: list = []

        # Data range for zoom clamping
        self._data_first: int = 0
        self._data_last:  int = 1

        # Blit cache
        # Pan state (middle-mouse drag)
        self._pan_start_px:   float | None = None
        self._pan_start_xlim: tuple | None = None

        self._bg = None
        self._canvas.mpl_connect("draw_event",          self._on_draw)
        self._canvas.mpl_connect("resize_event",        self._on_resize)
        self._canvas.mpl_connect("button_press_event",  self._on_press)
        self._canvas.mpl_connect("motion_notify_event", self._on_motion)
        self._canvas.mpl_connect("button_release_event",self._on_release)
        self._canvas.mpl_connect("scroll_event",        self._on_scroll)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas)

    # ------------------------------------------------------------------
    # Blit cache
    # ------------------------------------------------------------------

    def _on_draw(self, _event) -> None:
        self._bg = self._canvas.copy_from_bbox(self._ax.bbox)

    def _on_resize(self, _event) -> None:
        self._bg = None

    # ------------------------------------------------------------------
    # Range / zoom sync
    # ------------------------------------------------------------------

    def set_range(self, first: int, last: int) -> None:
        """Initialise xlim and clear all tags (called on fresh load)."""
        for line in self._tag_lines:
            line.remove()
        self._tag_lines.clear()
        self._data_first = first
        self._data_last  = last
        self._ax.set_xlim(first, last)
        self._bg = None
        self._canvas.draw_idle()

    def set_xlim(self, first: int, last: int) -> None:
        """Zoom/pan sync — no signal emitted to avoid feedback loops."""
        if first >= last:
            return
        self._ax.set_xlim(first, last)
        self._bg = None
        self._canvas.draw_idle()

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
    # Tagging
    # ------------------------------------------------------------------

    def add_tag(self, frame: int) -> None:
        """Add a gold vertical marker at *frame*."""
        line = self._ax.axvline(x=frame, color="gold", lw=1.2, zorder=3)
        self._tag_lines.append(line)
        self._bg = None
        self._canvas.draw_idle()

    # ------------------------------------------------------------------
    # Real-time update — blit playhead only
    # ------------------------------------------------------------------

    def update_cursor(self, frame: int) -> None:
        self._cursor.set_xdata([frame, frame])
        if self._bg is not None:
            self._canvas.restore_region(self._bg)
            self._ax.draw_artist(self._cursor)
            self._canvas.blit(self._ax.bbox)
        else:
            self._canvas.draw_idle()

    # ------------------------------------------------------------------
    # Click-to-seek
    # ------------------------------------------------------------------

    def _on_press(self, event) -> None:
        if event.inaxes is not self._ax:
            return
        if event.button == 2:  # middle mouse — start pan
            self._pan_start_px   = event.x
            self._pan_start_xlim = self._ax.get_xlim()
        elif event.button == 1:  # left click — seek
            self.seek_requested.emit(int(round(event.xdata)))

    def _on_motion(self, event) -> None:
        if self._pan_start_px is None or event.inaxes is not self._ax:
            return
        xlim  = self._pan_start_xlim
        span  = xlim[1] - xlim[0]
        w_px  = self._ax.get_window_extent().width
        if w_px <= 0:
            return
        dx    = -(event.x - self._pan_start_px) * span / w_px
        left  = max(float(self._data_first), xlim[0] + dx)
        left  = min(left, float(self._data_last) - span)
        right = left + span
        self._ax.set_xlim(left, right)
        self._bg = None
        self._canvas.draw_idle()
        self.visible_range_changed.emit(int(left), int(right))

    def _on_release(self, event) -> None:
        if event.button == 2:
            self._pan_start_px   = None
            self._pan_start_xlim = None
