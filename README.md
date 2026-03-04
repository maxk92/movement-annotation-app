# Movement Annotation App

Desktop GUI for reviewing and correcting **pre-computed player movement segmentations**
from DFL Bundesliga tracking data. Loads per-player trajectory CSVs, displays velocity
and segment timelines, and lets you drag boundaries or stamp manual movement tags before
saving corrected output CSVs.

---

## Features

- **Segment timeline** — coloured blocks (blue=walking, green=jogging, amber=running,
  red=sprinting) with draggable boundaries
- **Velocity sparkline** — full velocity signal with speed-category colour bands
- **Manual annotation timeline** — stamp gold markers at any frame; saved as a separate
  `_manual.csv` with interval-based `movement_id`
- **Pitch panel** — player position dot + active-segment trajectory overlay
- **Video sync** — video and tracking data stay in sync; click to seek from any timeline
- **Zoom / pan** — scroll wheel zooms all three timeline strips simultaneously;
  middle-mouse pans
- **Visibility toggles** — hide/show individual timeline strips

---

## Requirements

- Python 3.11 or 3.12
- PySide6 ≥ 6.7
- matplotlib ≥ 3.9
- numpy ≥ 1.26
- pandas ≥ 2.2

Install with:
```bash
pip install -r requirements.txt
```

---

## Setup and running

### Linux / macOS

```bash
cd movement-annotation-app
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

### Windows (with Python)

```bat
cd movement-annotation-app
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Before running on Windows, open `config.py` and update the five path constants
(`VIDEO_DIR`, `TRAJECTORY_DIR`, `DISCRETE_MOVEMENTS_DIR`, `OUTPUT_DIR`, `OFFSETS_FILE`)
to point to the correct locations on your machine:

```python
VIDEO_DIR      = r"D:\data\videos_openData2223"
TRAJECTORY_DIR = r"D:\data\movement_trajectories"
# ... etc.
```

---

## Data requirements

The app expects data produced by the `extract_discrete_efforts.ipynb` notebook:

| Path (from `config.py`)  | Content |
|---|---|
| `TRAJECTORY_DIR/{match_id}/*.csv` | Per-player trajectory CSVs with columns `frame`, `x`, `y`, `velocity`, `movement_id`, `half` |
| `DISCRETE_MOVEMENTS_DIR/{match_id}.csv` | Speed category per movement (columns: `player`, `speed_category`) |
| `VIDEO_DIR/{video_file}.mp4` | Full-match video at 25 fps |
| `OFFSETS_FILE` | JSON with per-match, per-half video timestamp offsets |

---

## Usage

1. **Select Match / Player / Half** from the dropdowns and click **Load**.
2. Use the **video controls** (space = play/pause, arrow keys for frame stepping) to
   navigate.
3. **Drag a segment boundary** in the segmentation timeline to correct it.
4. Click a **segment block** to select it and see its details in the info bar.
5. Click **New Movement** to stamp a manual tag at the current frame on the manual
   annotation strip. Tags define interval boundaries in the `_manual.csv` output.
6. **Zoom** with the scroll wheel over any timeline strip; **pan** with middle-mouse.
   Toggle strips with the checkboxes above.
7. Click **Save** to write:
   - `OUTPUT_DIR/{match_id}/{player_file}.csv` — corrected trajectory with updated
     `movement_id` boundaries
   - `OUTPUT_DIR/{match_id}/{player_stem}_manual.csv` — manual annotations
     (only if at least one "New Movement" tag was placed)
8. **Reset** discards all unsaved edits and reloads the original CSV.

### Video offset calibration

If tracking frame 0 does not align with the video start, use the **"Set offset here"**
button in the video panel: seek the video to the exact moment that corresponds to
tracking frame 0, then click the button. The offset is stored for the session.
For persistence, update `OFFSETS_FILE` manually.

---

## Output CSV format

### Corrected trajectory (`{player_file}.csv`)

Same schema as input; only the `movement_id` column changes where boundaries were moved.

### Manual annotations (`{player_stem}_manual.csv`)

| Column | Description |
|---|---|
| `frame` | Tracking frame number |
| `movement_id` | Interval index (0, 1, 2, …) defined by the stamped tags |
| `annotation_source` | Always `"manual"` |
| *(all other columns from the input CSV)* | Unchanged |

---

## Packaging for Windows (standalone .exe)

Build the executable **on a Windows machine** using PyInstaller:

```bat
cd movement-annotation-app
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install pyinstaller
pyinstaller movement_annotation_app.spec
```

The output is `dist\MovementAnnotationApp\MovementAnnotationApp.exe` plus all required
DLLs in the same folder. Copy the entire `dist\MovementAnnotationApp\` directory to
the target machine — no Python installation needed there.

**Before building**, update `config.py` with the Windows data paths (see above).

> **Note**: PyInstaller cross-compilation is not supported — the `.exe` must be built
> on Windows. If you encounter "missing module" errors during the build, add the module
> to `hiddenimports` in `movement_annotation_app.spec` and rebuild.
