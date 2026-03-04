"""
TimelineWidget — a QGraphicsView-based interactive segment timeline.

Features:
  • Coloured segment blocks (colour = speed category)
  • Draggable boundary handles between adjacent segments
  • Red playhead that follows the video position (also draggable for seeking)
  • Click on a segment body → select it and seek video to segment start
  • Scroll-wheel zoom on the time axis; middle-button or right-drag pan
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from config import CATEGORY_COLORS

# -----------------------------------------------------------------------
# Layout constants
# -----------------------------------------------------------------------
TRACK_H      = 30    # height of segment blocks (px)
HANDLE_W     = 8     # width of draggable boundary handle (px)
PLAYHEAD_W   = 2     # playhead line width (px)
PX_PER_FRAME = 0.1   # initial scale: 0.1 px per frame
TOP_MARGIN   = 6
BOTTOM_MARGIN = 6


# -----------------------------------------------------------------------
# Graphics items
# -----------------------------------------------------------------------

class SegmentItem(QGraphicsRectItem):
    """Coloured block representing one discrete movement."""

    def __init__(
        self,
        seg_idx: int,
        start_px: float,
        width_px: float,
        color: QColor,
    ) -> None:
        super().__init__(0, TOP_MARGIN, width_px, TRACK_H)
        self.seg_idx = seg_idx
        self.setPos(start_px, 0)
        self.setBrush(QBrush(color))
        self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setAcceptHoverEvents(True)
        self._selected = False

    def set_selected_visual(self, selected: bool) -> None:
        self._selected = selected
        pen = QPen(QColor("white"), 1.5) if selected else QPen(Qt.PenStyle.NoPen)
        self.setPen(pen)
        self.update()


class HandleItem(QGraphicsRectItem):
    """Thin draggable rect sitting on a segment boundary."""

    def __init__(
        self,
        seg_idx: int,
        side: str,          # "start" or "end"
        x_px: float,
        parent_view: "TimelineWidget",
    ) -> None:
        super().__init__(-HANDLE_W / 2, TOP_MARGIN - 2, HANDLE_W, TRACK_H + 4)
        self.seg_idx  = seg_idx
        self.side     = side
        self._view    = parent_view

        self.setPos(x_px, 0)
        self.setBrush(QBrush(QColor("#DDDDDD")))
        self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setAcceptHoverEvents(True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))

        self._dragging = False
        self._drag_start_scene_x: float = 0.0

    # ---- Qt event overrides ----

    def hoverEnterEvent(self, _event) -> None:
        self.setBrush(QBrush(QColor("white")))

    def hoverLeaveEvent(self, _event) -> None:
        self.setBrush(QBrush(QColor("#DDDDDD")))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_start_scene_x = event.scenePos().x()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            new_frame = self._view.scene_x_to_frame(event.scenePos().x())
            self._view.handle_drag(self.seg_idx, self.side, new_frame)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            self._dragging = False
            self._view.handle_drag_end(self.seg_idx, self.side)
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class PlayheadItem(QGraphicsRectItem):
    """Vertical red line tracking the current video frame. Also draggable."""

    def __init__(self, parent_view: "TimelineWidget") -> None:
        super().__init__(-PLAYHEAD_W / 2, 0, PLAYHEAD_W, TOP_MARGIN + TRACK_H + BOTTOM_MARGIN)
        self._view = parent_view
        self.setBrush(QBrush(QColor("red")))
        self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setZValue(10)
        self.setAcceptHoverEvents(True)
        self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
        self._dragging = False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            frame = self._view.scene_x_to_frame(event.scenePos().x())
            self._view.seek_requested.emit(frame)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._dragging = False
        event.accept()


# -----------------------------------------------------------------------
# Main widget
# -----------------------------------------------------------------------

class TimelineWidget(QWidget):
    seek_requested    = Signal(int)                    # frame
    boundary_changed  = Signal(int, str, int)          # seg_idx, side, new_frame
    segment_selected  = Signal(int)                    # seg_idx
    visible_range_changed = Signal(int, int)           # first_visible_frame, last_visible_frame

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumHeight(TRACK_H + TOP_MARGIN + BOTTOM_MARGIN + 20)

        self._scene = QGraphicsScene(self)
        self._view  = _InnerView(self._scene, self)
        self._view.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self._view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self._view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._view.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._view)

        self._px_per_frame: float = PX_PER_FRAME
        self._first_frame:  int   = 0
        self._last_frame:   int   = 0
        self._segments: list      = []   # list[Segment] from data_manager

        # Graphics items (rebuilt on redraw)
        self._seg_items:    list[SegmentItem] = []
        self._handle_items: list[HandleItem]  = []
        self._playhead: PlayheadItem | None   = None
        self._selected_seg_idx: int           = -1

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_segments(self, segments: list, first_frame: int, last_frame: int) -> None:
        """Rebuild the entire timeline from the current segment list."""
        self._segments   = segments
        self._first_frame = first_frame
        self._last_frame  = last_frame
        self._rebuild()
        self._emit_visible_range()

    def update_playhead(self, frame: int) -> None:
        if self._playhead is None:
            return
        x = self._frame_to_scene_x(frame)
        self._playhead.setPos(x, 0)

        # Auto-scroll: keep the playhead inside the visible viewport
        vp = self._view.viewport()
        scene_left  = self._view.mapToScene(vp.rect().topLeft()).x()
        scene_right = self._view.mapToScene(vp.rect().topRight()).x()
        if x > scene_right or x < scene_left:
            self._view.centerOn(x, 0)
            self._emit_visible_range()

    def _emit_visible_range(self) -> None:
        """Compute the currently visible frame range and emit visible_range_changed."""
        vp = self._view.viewport()
        vp_rect = vp.rect()
        if vp_rect.width() <= 0 or self._px_per_frame <= 0:
            return
        scene_left  = self._view.mapToScene(vp_rect.topLeft()).x()
        scene_right = self._view.mapToScene(vp_rect.topRight()).x()
        first = int(scene_left  / self._px_per_frame) + self._first_frame
        last  = int(scene_right / self._px_per_frame) + self._first_frame
        first = max(self._first_frame, min(self._last_frame, first))
        last  = max(self._first_frame, min(self._last_frame, last))
        if first < last:
            self.visible_range_changed.emit(first, last)

    def select_segment(self, seg_idx: int) -> None:
        for item in self._seg_items:
            item.set_selected_visual(item.seg_idx == seg_idx)
        self._selected_seg_idx = seg_idx

    # ------------------------------------------------------------------
    # Coordinate helpers
    # ------------------------------------------------------------------

    def _frame_to_scene_x(self, frame: int) -> float:
        return (frame - self._first_frame) * self._px_per_frame

    def scene_x_to_frame(self, scene_x: float) -> int:
        frame = int(scene_x / self._px_per_frame) + self._first_frame
        return max(self._first_frame, min(self._last_frame, frame))

    # ------------------------------------------------------------------
    # Build / rebuild scene
    # ------------------------------------------------------------------

    def _rebuild(self) -> None:
        self._scene.clear()
        self._seg_items.clear()
        self._handle_items.clear()
        self._playhead = None

        if not self._segments:
            return

        total_px = self._frame_to_scene_x(self._last_frame)
        scene_h  = TOP_MARGIN + TRACK_H + BOTTOM_MARGIN

        # Background strip
        bg = self._scene.addRect(
            0, 0, total_px, scene_h,
            QPen(Qt.PenStyle.NoPen),
            QBrush(QColor("#1e1e1e")),
        )
        bg.setZValue(-1)

        for i, seg in enumerate(self._segments):
            x_start = self._frame_to_scene_x(seg.start_frame)
            x_end   = self._frame_to_scene_x(seg.end_frame)
            w       = max(x_end - x_start, 1.0)
            color   = QColor(seg.color)
            color.setAlpha(200)

            item = SegmentItem(i, x_start, w, color)
            self._scene.addItem(item)
            self._seg_items.append(item)

            # Right-edge handle (shared boundary with next segment)
            if i < len(self._segments) - 1:
                handle = HandleItem(i, "end", x_end, self)
                self._scene.addItem(handle)
                self._handle_items.append(handle)

        # Playhead (drawn last so it sits on top)
        self._playhead = PlayheadItem(self)
        self._scene.addItem(self._playhead)

        self._scene.setSceneRect(0, 0, total_px, scene_h)
        self._view.setSceneRect(0, 0, total_px, scene_h)

    # ------------------------------------------------------------------
    # Handle drag callbacks (called by HandleItem)
    # ------------------------------------------------------------------

    def handle_drag(self, seg_idx: int, side: str, new_frame: int) -> None:
        """Live-update handle position during drag (visual only)."""
        # Find the handle item and move it
        for h in self._handle_items:
            if h.seg_idx == seg_idx and h.side == side:
                x = self._frame_to_scene_x(new_frame)
                h.setPos(x, 0)
                break

        # Also resize the adjacent segment blocks visually
        for item in self._seg_items:
            if item.seg_idx == seg_idx:
                seg = self._segments[seg_idx]
                if side == "end":
                    x_start = self._frame_to_scene_x(seg.start_frame)
                    item.setPos(x_start, 0)
                    w = max(self._frame_to_scene_x(new_frame) - x_start, 1.0)
                    item.setRect(0, TOP_MARGIN, w, TRACK_H)
                else:
                    x_end = self._frame_to_scene_x(seg.end_frame)
                    item.setPos(self._frame_to_scene_x(new_frame), 0)
                    w = max(x_end - self._frame_to_scene_x(new_frame), 1.0)
                    item.setRect(0, TOP_MARGIN, w, TRACK_H)
            elif item.seg_idx == seg_idx + 1 and side == "end":
                next_seg = self._segments[seg_idx + 1]
                x_start = self._frame_to_scene_x(new_frame + 1)
                item.setPos(x_start, 0)
                w = max(self._frame_to_scene_x(next_seg.end_frame) - x_start, 1.0)
                item.setRect(0, TOP_MARGIN, w, TRACK_H)
            elif item.seg_idx == seg_idx - 1 and side == "start":
                prev_seg = self._segments[seg_idx - 1]
                x_start = self._frame_to_scene_x(prev_seg.start_frame)
                item.setPos(x_start, 0)
                w = max(self._frame_to_scene_x(new_frame - 1) - x_start, 1.0)
                item.setRect(0, TOP_MARGIN, w, TRACK_H)

    def handle_drag_end(self, seg_idx: int, side: str) -> None:
        """Commit the boundary after drag ends — find the final handle position."""
        for h in self._handle_items:
            if h.seg_idx == seg_idx and h.side == side:
                frame = self.scene_x_to_frame(h.scenePos().x())
                self.boundary_changed.emit(seg_idx, side, frame)
                return

    # ------------------------------------------------------------------
    # Mouse click on scene (segment selection / seeking)
    # ------------------------------------------------------------------

    def scene_clicked(self, scene_pos: QPointF) -> None:
        items = self._scene.items(scene_pos)
        for item in items:
            if isinstance(item, SegmentItem):
                self.select_segment(item.seg_idx)
                self.segment_selected.emit(item.seg_idx)
                seg = self._segments[item.seg_idx]
                self.seek_requested.emit(seg.start_frame)
                return
        # Click on empty area → seek to that frame
        frame = self.scene_x_to_frame(scene_pos.x())
        self.seek_requested.emit(frame)

    # ------------------------------------------------------------------
    # Zoom
    # ------------------------------------------------------------------

    def zoom(self, factor: float, anchor_frame: int | None = None) -> None:
        new_scale = max(0.01, min(10.0, self._px_per_frame * factor))
        self._px_per_frame = new_scale
        self._rebuild()
        if anchor_frame is not None:
            x = self._frame_to_scene_x(anchor_frame)
            self._view.centerOn(x, 0)
        self._emit_visible_range()

    def set_xlim(self, first: int, last: int) -> None:
        """Sync visible range from a sibling widget (no signal emitted)."""
        if last <= first or not self._segments:
            return
        vp_w = self._view.viewport().width()
        if vp_w <= 0:
            return
        new_scale = vp_w / (last - first)
        self._px_per_frame = max(0.01, min(10.0, new_scale))
        self._rebuild()
        center_x = self._frame_to_scene_x((first + last) // 2)
        self._view.centerOn(center_x, 0)


class _InnerView(QGraphicsView):
    """QGraphicsView subclass that handles zoom and click forwarding."""

    def __init__(self, scene: QGraphicsScene, outer: TimelineWidget) -> None:
        super().__init__(scene)
        self._outer = outer
        self._panning = False
        self._pan_start_x: float = 0.0
        self.setMouseTracking(True)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        factor = 1.15 if delta > 0 else 1 / 1.15
        scene_x = self.mapToScene(event.position().toPoint()).x()
        anchor_frame = self._outer.scene_x_to_frame(scene_x)
        self._outer.zoom(factor, anchor_frame)
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self._panning = True
            self._pan_start_x = event.position().x()
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            event.accept()
        else:
            # Forward click to outer for selection/seek logic
            scene_pos = self.mapToScene(event.position().toPoint())
            self._outer.scene_clicked(scene_pos)
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._panning:
            dx = event.position().x() - self._pan_start_x
            self._pan_start_x = event.position().x()
            sb = self.horizontalScrollBar()
            sb.setValue(sb.value() - int(dx))
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self._panning = False
            self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self._outer._emit_visible_range()
