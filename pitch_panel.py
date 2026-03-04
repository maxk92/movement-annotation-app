"""
PitchPanel — matplotlib football pitch embedded in a Qt widget.

Uses matplotlib blitting for the animated elements (current position
dot and active-segment line) so only those artists are redrawn on each
timer tick, not the entire pitch + trajectory.
"""

from __future__ import annotations

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from config import PITCH_LENGTH, PITCH_WIDTH


class PitchPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        fig = Figure(figsize=(5, 4), tight_layout=True)
        fig.patch.set_facecolor("#1a472a")
        self._canvas = FigureCanvasQTAgg(fig)
        self._ax = fig.add_subplot(111)
        self._draw_pitch()

        # Static artist — drawn once as part of the background
        (self._traj_line,) = self._ax.plot([], [], color="#CCCCCC", lw=0.6, zorder=2)

        # Animated artists — only these are redrawn on each tick via blitting
        (self._seg_line,) = self._ax.plot([], [], color="#FFFFFF", lw=2.0,
                                          zorder=3, animated=True)
        (self._dot,)      = self._ax.plot([], [], "o", color="yellow",
                                          markersize=8, zorder=5, animated=True)

        # Cached background (invalidated on resize or full redraw)
        self._bg = None
        self._canvas.mpl_connect("draw_event",   self._on_draw)
        self._canvas.mpl_connect("resize_event", self._on_resize)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas)

    # ------------------------------------------------------------------
    # Pitch drawing
    # ------------------------------------------------------------------

    def _draw_pitch(self) -> None:
        import matplotlib.patches as mpatches
        ax  = self._ax
        ax.set_facecolor("#2d6a2d")
        ax.set_aspect("equal")
        ax.set_xlim(-PITCH_LENGTH / 2 - 2, PITCH_LENGTH / 2 + 2)
        ax.set_ylim(-PITCH_WIDTH  / 2 - 2, PITCH_WIDTH  / 2 + 2)
        ax.axis("off")

        lw  = 1.2
        col = "white"
        hw  = PITCH_LENGTH / 2
        hh  = PITCH_WIDTH  / 2

        ax.plot([-hw, hw, hw, -hw, -hw], [-hh, -hh, hh, hh, -hh], color=col, lw=lw)
        ax.plot([0, 0], [-hh, hh], color=col, lw=lw)

        ax.add_patch(mpatches.Circle((0, 0), 9.15, fill=False, color=col, lw=lw))
        ax.plot(0, 0, ".", color=col, markersize=3)

        for sign in (-1, 1):
            x0 = sign * hw
            x1 = sign * (hw - 16.5)
            ax.plot([x0, x1, x1, x0], [-20.16, -20.16, 20.16, 20.16], color=col, lw=lw)
            x2 = sign * (hw - 5.5)
            ax.plot([x0, x2, x2, x0], [-9.16, -9.16, 9.16, 9.16], color=col, lw=lw)
            ax.plot(sign * (hw - 11), 0, ".", color=col, markersize=3)
            theta = np.linspace(-np.pi / 2, np.pi / 2, 80)
            arc_x = sign * (hw - 11) + 9.15 * np.cos(theta) * (-sign)
            arc_y = 9.15 * np.sin(theta)
            outside = (arc_x * sign) < (sign * (hw - 16.5)) * sign
            if np.any(outside):
                ax.plot(arc_x[outside], arc_y[outside], color=col, lw=lw)

    # ------------------------------------------------------------------
    # Blit cache management
    # ------------------------------------------------------------------

    def _on_draw(self, _event) -> None:
        """Cache the background (everything except animated artists) after any full redraw."""
        self._bg = self._canvas.copy_from_bbox(self._ax.bbox)

    def _on_resize(self, _event) -> None:
        """Invalidate cache on resize; the next draw_event will refresh it."""
        self._bg = None

    def _full_redraw(self) -> None:
        """Force a complete canvas redraw (re-caches the background)."""
        self._canvas.draw()

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------

    def set_full_trajectory(self, x: np.ndarray, y: np.ndarray) -> None:
        """Call once after data load to draw the grey background trajectory."""
        valid = np.isfinite(x) & np.isfinite(y)
        self._traj_line.set_data(x[valid], y[valid])
        # Clear animated artists so they don't linger between player loads
        self._seg_line.set_data([], [])
        self._dot.set_data([], [])
        self._full_redraw()

    # ------------------------------------------------------------------
    # Real-time update — called every ~50 ms via SyncController
    # ------------------------------------------------------------------

    def update_frame(
        self,
        frame: int,
        px: float,
        py: float,
        seg_x: np.ndarray,
        seg_y: np.ndarray,
        seg_color: str,
    ) -> None:
        valid = np.isfinite(seg_x) & np.isfinite(seg_y)
        self._seg_line.set_data(seg_x[valid], seg_y[valid])
        self._seg_line.set_color(seg_color)

        if np.isfinite(px) and np.isfinite(py):
            self._dot.set_data([px], [py])
        else:
            self._dot.set_data([], [])

        if self._bg is not None:
            self._canvas.restore_region(self._bg)
            self._ax.draw_artist(self._seg_line)
            self._ax.draw_artist(self._dot)
            self._canvas.blit(self._ax.bbox)
        else:
            self._canvas.draw_idle()

    def highlight_segment(self, seg_x: np.ndarray, seg_y: np.ndarray, color: str) -> None:
        """Highlight a specific segment without waiting for the next timer tick."""
        valid = np.isfinite(seg_x) & np.isfinite(seg_y)
        self._seg_line.set_data(seg_x[valid], seg_y[valid])
        self._seg_line.set_color(color)
        if self._bg is not None:
            self._canvas.restore_region(self._bg)
            self._ax.draw_artist(self._seg_line)
            self._ax.draw_artist(self._dot)
            self._canvas.blit(self._ax.bbox)
        else:
            self._canvas.draw_idle()
