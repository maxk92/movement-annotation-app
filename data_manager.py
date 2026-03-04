"""
DataManager — loads a player trajectory CSV, exposes the segment model,
handles in-memory edits, and saves the result.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from config import TRAJECTORY_DIR, DISCRETE_MOVEMENTS_DIR, OUTPUT_DIR, CATEGORY_COLORS


@dataclass
class Segment:
    movement_id: int
    start_frame: int
    end_frame: int          # inclusive
    speed_category: str = "unknown"

    @property
    def duration_frames(self) -> int:
        return self.end_frame - self.start_frame + 1

    @property
    def color(self) -> str:
        return CATEGORY_COLORS.get(self.speed_category, CATEGORY_COLORS["unknown"])


class DataManager:
    """Owns the trajectory DataFrame and the editable segment list."""

    def __init__(self) -> None:
        self.df: Optional[pd.DataFrame] = None
        self.segments: list[Segment] = []
        self.match_id: str = ""
        self.player_file: str = ""   # basename, e.g. "Home_Jan Thielmann_11.csv"
        self.current_half: str = "firstHalf"

        # numpy arrays for fast frame-indexed lookups (populated on load)
        self._frames: np.ndarray = np.array([])
        self._x: np.ndarray = np.array([])
        self._y: np.ndarray = np.array([])
        self._velocity: np.ndarray = np.array([])

        # frame → row-index lookup (dict for O(1) access)
        self._frame_to_idx: dict[int, int] = {}

        # Manual annotation tags (frame numbers)
        self.manual_tags: list[int] = []

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def load(self, match_id: str, player_file: str, half: str = "firstHalf") -> None:
        """Load a trajectory CSV, filter to the selected half, and derive segments."""
        path = os.path.join(TRAJECTORY_DIR, match_id, player_file)
        full_df = pd.read_csv(path)
        self.match_id = match_id
        self.player_file = player_file
        self.current_half = half

        # Filter to the selected half when the column is present
        if "half" in full_df.columns:
            filtered = full_df[full_df["half"] == half].reset_index(drop=True)
            self.df = filtered if len(filtered) > 0 else full_df
        else:
            self.df = full_df

        # Build fast lookup arrays
        self._frames   = self.df["frame"].to_numpy(dtype=int)
        self._x        = self.df["x"].to_numpy(dtype=float)
        self._y        = self.df["y"].to_numpy(dtype=float)
        vel_raw        = self.df["velocity"].to_numpy(dtype=float)
        self._velocity = np.where(np.isfinite(vel_raw), vel_raw, 0.0)

        self._frame_to_idx = {int(f): i for i, f in enumerate(self._frames)}

        self.manual_tags = []
        self._build_segments()

    def available_players(self, match_id: str) -> list[str]:
        """Return sorted list of CSV basenames for a given match."""
        d = os.path.join(TRAJECTORY_DIR, match_id)
        if not os.path.isdir(d):
            return []
        return sorted(f for f in os.listdir(d) if f.endswith(".csv"))

    def available_halves(self, match_id: str, player_file: str) -> list[str]:
        """Return which halves have data for this player CSV."""
        path = os.path.join(TRAJECTORY_DIR, match_id, player_file)
        if not os.path.exists(path):
            return ["firstHalf", "secondHalf"]
        try:
            df = pd.read_csv(path, usecols=["half"])
            halves = sorted(df["half"].dropna().unique().tolist())
            return halves if halves else ["firstHalf", "secondHalf"]
        except Exception:
            return ["firstHalf", "secondHalf"]

    def available_matches(self) -> list[str]:
        if not os.path.isdir(TRAJECTORY_DIR):
            return []
        return sorted(
            d for d in os.listdir(TRAJECTORY_DIR)
            if os.path.isdir(os.path.join(TRAJECTORY_DIR, d))
        )

    # ------------------------------------------------------------------
    # Segment model
    # ------------------------------------------------------------------

    def _build_segments(self) -> None:
        """Derive segment boundaries from movement_id transitions."""
        ids   = self.df["movement_id"].to_numpy(dtype=int)
        frames = self._frames

        # Load speed categories from discrete_movements CSV if available
        category_map = self._load_category_map()

        self.segments = []
        prev_id      = int(ids[0])
        start_idx    = 0
        seg_position = 0   # positional index within this player's segments

        for i in range(1, len(ids)):
            if ids[i] != prev_id:
                seg = Segment(
                    movement_id    = prev_id,
                    start_frame    = int(frames[start_idx]),
                    end_frame      = int(frames[i - 1]),
                    speed_category = category_map.get(seg_position, "unknown"),
                )
                self.segments.append(seg)
                prev_id      = int(ids[i])
                start_idx    = i
                seg_position += 1

        # Last segment
        self.segments.append(Segment(
            movement_id    = prev_id,
            start_frame    = int(frames[start_idx]),
            end_frame      = int(frames[-1]),
            speed_category = category_map.get(seg_position, "unknown"),
        ))

    def _load_category_map(self) -> dict[int, str]:
        """Return {movement_id: speed_category} for the current player."""
        path = os.path.join(DISCRETE_MOVEMENTS_DIR, f"{self.match_id}.csv")
        if not os.path.exists(path):
            return {}
        dm = pd.read_csv(path)
        # Filter to this player by name (derived from file basename)
        player_name = self._player_name_from_file(self.player_file)
        if player_name and "player" in dm.columns:
            dm = dm[dm["player"] == player_name]
        if "speed_category" not in dm.columns:
            return {}
        # movement_id is the positional rank within this player's rows
        # (discrete_movements has one row per movement in order)
        return {
            i: str(row["speed_category"])
            for i, (_, row) in enumerate(dm.iterrows())
        }

    @staticmethod
    def _player_name_from_file(filename: str) -> str:
        """Extract player name from filename like 'Home_Jan Thielmann_11.csv'."""
        # Format: {team}_{name}_{idx}.csv
        stem = filename.replace(".csv", "")
        parts = stem.split("_", 1)   # split off team prefix
        if len(parts) < 2:
            return ""
        name_and_idx = parts[1]
        # Remove trailing _<number>
        tokens = name_and_idx.rsplit("_", 1)
        if len(tokens) == 2 and tokens[1].isdigit():
            return tokens[0]
        return name_and_idx

    # ------------------------------------------------------------------
    # Frame-level queries
    # ------------------------------------------------------------------

    def get_position_at_frame(self, frame: int) -> tuple[float, float]:
        idx = self._frame_to_idx.get(frame)
        if idx is None:
            return (float("nan"), float("nan"))
        return (float(self._x[idx]), float(self._y[idx]))

    def get_velocity_at_frame(self, frame: int) -> float:
        idx = self._frame_to_idx.get(frame)
        if idx is None:
            return 0.0
        return float(self._velocity[idx])

    def get_velocity_series(self) -> tuple[np.ndarray, np.ndarray]:
        """Returns (frames, velocities) arrays for the full sparkline."""
        return self._frames.copy(), self._velocity.copy()

    def get_trajectory_for_segment(self, seg_idx: int) -> tuple[np.ndarray, np.ndarray]:
        """Returns (x, y) arrays for all frames of a segment (NaN rows included)."""
        if not self.segments or seg_idx >= len(self.segments):
            return np.array([]), np.array([])
        seg = self.segments[seg_idx]
        mask = (self._frames >= seg.start_frame) & (self._frames <= seg.end_frame)
        return self._x[mask], self._y[mask]

    def segment_at_frame(self, frame: int) -> int:
        """Return index of the segment containing `frame`, or -1."""
        for i, seg in enumerate(self.segments):
            if seg.start_frame <= frame <= seg.end_frame:
                return i
        return -1

    @property
    def first_frame(self) -> int:
        return int(self._frames[0]) if len(self._frames) else 0

    @property
    def last_frame(self) -> int:
        return int(self._frames[-1]) if len(self._frames) else 0

    # ------------------------------------------------------------------
    # Editing
    # ------------------------------------------------------------------

    def update_segment_boundary(
        self, seg_idx: int, side: str, new_frame: int
    ) -> None:
        """
        Move the left ('start') or right ('end') boundary of segment seg_idx.
        The adjacent segment's boundary is updated accordingly so segments
        remain contiguous.  Enforces a minimum width of 5 frames.
        """
        segs = self.segments
        seg  = segs[seg_idx]
        MIN  = 5

        if side == "start":
            # new_frame must be between previous segment end+1 and this seg's end-MIN
            lo = (segs[seg_idx - 1].start_frame + MIN) if seg_idx > 0 else self.first_frame
            hi = seg.end_frame - MIN
            new_frame = max(lo, min(hi, new_frame))
            old_boundary = seg.start_frame
            seg.start_frame = new_frame
            if seg_idx > 0:
                segs[seg_idx - 1].end_frame = new_frame - 1
        else:  # "end"
            lo = seg.start_frame + MIN
            hi = (segs[seg_idx + 1].end_frame - MIN) if seg_idx < len(segs) - 1 else self.last_frame
            new_frame = max(lo, min(hi, new_frame))
            old_boundary = seg.end_frame
            seg.end_frame = new_frame
            if seg_idx < len(segs) - 1:
                segs[seg_idx + 1].start_frame = new_frame + 1

        self._apply_segments_to_df()

    def _apply_segments_to_df(self) -> None:
        """Rewrite the movement_id column in the DataFrame from the segment list."""
        new_ids = self.df["movement_id"].to_numpy(dtype=int).copy()
        for seg in self.segments:
            mask = (self._frames >= seg.start_frame) & (self._frames <= seg.end_frame)
            new_ids[mask] = seg.movement_id
        self.df["movement_id"] = new_ids

    # ------------------------------------------------------------------
    # Saving
    # ------------------------------------------------------------------

    def save(self, custom_path: str = "") -> str:
        """Write the modified trajectory CSV. Returns the path written."""
        if self.df is None:
            raise RuntimeError("No data loaded.")

        if custom_path:
            out_path = custom_path
        else:
            out_dir = os.path.join(OUTPUT_DIR, self.match_id)
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, self.player_file)

        self.df.to_csv(out_path, index=False)
        return out_path

    def add_manual_tag(self, frame: int) -> None:
        """Record a tag frame (no duplicates)."""
        if frame not in self.manual_tags:
            self.manual_tags.append(frame)

    def save_manual(self, custom_path: str = "") -> str:
        """Write a *_manual.csv where rows carry movement_id from tag intervals."""
        if self.df is None:
            raise RuntimeError("No data loaded.")

        out_df = self.df.copy()
        boundaries = [self.first_frame] + sorted(self.manual_tags)

        # Assign movement_id by interval; last interval extends to last_frame
        for i, start in enumerate(boundaries):
            end = boundaries[i + 1] - 1 if i + 1 < len(boundaries) else self.last_frame
            mask = (self._frames >= start) & (self._frames <= end)
            out_df.loc[mask, "movement_id"] = i

        out_df["annotation_source"] = "manual"

        if custom_path:
            out_path = custom_path
        else:
            out_dir = os.path.join(OUTPUT_DIR, self.match_id)
            os.makedirs(out_dir, exist_ok=True)
            stem = self.player_file.replace(".csv", "")
            out_path = os.path.join(out_dir, f"{stem}_manual.csv")

        out_df.to_csv(out_path, index=False)
        return out_path

    def count_modified_segments(self, original_df: pd.DataFrame) -> int:
        """Count how many rows have a different movement_id vs the original DataFrame."""
        if self.df is None or original_df is None:
            return 0
        return int((self.df["movement_id"] != original_df["movement_id"]).sum())
