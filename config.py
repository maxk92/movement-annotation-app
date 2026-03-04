import os

FPS = 25

VIDEO_DIR = "/home/max/drive/data/videos_openData2223"
TRAJECTORY_DIR = "/home/max/drive/projects/runs-in-behind/data/movement_trajectories"
DISCRETE_MOVEMENTS_DIR = "/home/max/drive/projects/runs-in-behind/data/discrete_movements"
OUTPUT_DIR = "/home/max/drive/projects/runs-in-behind/data/movement_trajectories_annotated"
OFFSETS_FILE = "/home/max/drive/projects/runs-in-behind/data/offsets_idsse_videos.json"

# Map match ID → video filename.
MATCHES: dict[str, dict] = {
    "J03WMX": {"video": "SF_34ST_KOE_FCB.mp4"},
    "J03WPY": {"video": "SF_12ST_F95_FCN.mp4"},
}

# Speed-category colours (matplotlib / CSS names)
CATEGORY_COLORS = {
    "walking":   "#5B9BD5",   # blue
    "jogging":   "#70AD47",   # green
    "running":   "#FFC000",   # amber
    "sprinting": "#FF0000",   # red
    "unknown":   "#AAAAAA",   # grey
}

# Pitch dimensions (DFL coordinate system, metres)
PITCH_LENGTH = 105.0   # x: −52.5 to +52.5
PITCH_WIDTH  = 68.0    # y: −34   to +34
