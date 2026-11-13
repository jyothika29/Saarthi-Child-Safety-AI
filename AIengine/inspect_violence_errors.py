import cv2
from pathlib import Path

ROOT = Path("datasets/RWF-2000")
OUTPUT = Path("AIengine/violence_error_frames")

VIDEOS = [
    ROOT / "val/Val_Fight/6Rl7q_kXYbg_0.avi",
    ROOT / "val/Val_Fight/Q0v2MB0b_0.avi",
    ROOT / "val/Val_NonFight/1MVS2QPWbHc_0.avi",
    ROOT / "val/Val_NonFight/1W8hsVvyKt4_0.avi"
]

FRAMES_PER_VIDEO = 8

OUTPUT.mkdir(parents=True, exist_ok=True)

for video_path in VIDEOS:
    if not video_path.exists():
        print(f"Video not found: {video_path}")
        continue

    cap = cv2.VideoCapture(str(video_path))

    if not cap.isOpened():
        print(f"Cannot open: {video_path}")
        continue

    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if frame_count <= 0:
        print(f"No frames found: {video_path}")
        cap.release()
        continue

    video_output = OUTPUT / video_path.stem
    video_output.mkdir(parents=True, exist_ok=True)

    indices = [
        round(i * (frame_count - 1) / (FRAMES_PER_VIDEO - 1))
        for i in range(FRAMES_PER_VIDEO)
    ]

    for frame_index in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        ret, frame = cap.read()

        if not ret:
            print(f"Could not read frame {frame_index}: {video_path.name}")
            continue

        frame_path = video_output / f"frame_{frame_index:04d}.jpg"

        if not cv2.imwrite(str(frame_path), frame):
            print(f"Could not save: {frame_path}")
            continue

    cap.release()
    print(f"Saved frames: {video_path.name} -> {video_output}")

print(f"\nFinished. Frames saved in: {OUTPUT.resolve()}")