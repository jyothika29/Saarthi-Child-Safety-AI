import cv2
import random
from pathlib import Path

ROOT = Path("datasets/RWF-2000")

FOLDERS = {
"Train Fight": ROOT / "train/Train_Fight",
"Train NonFight": ROOT / "train/Train_NonFight",
"Validation Fight": ROOT / "val/Val_Fight",
"Validation NonFight": ROOT / "val/Val_NonFight"
}

random.seed(42)

for label, folder in FOLDERS.items():
    videos = list(folder.glob("*.avi"))

    print(f"\n{label}: {len(videos)} videos")

    if not videos:
        print("ERROR: No videos found")
        continue

    samples = random.sample(videos, min(3, len(videos)))

    for video in samples:
        cap = cv2.VideoCapture(str(video))

        if not cap.isOpened():
            print(f"FAIL: {video.name}")
            cap.release()
            continue

        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_count // 2)
        ret, frame = cap.read()

        status = "PASS" if ret and frame is not None else "FAIL"

        print(
            f"{video.name} | {status} | "
            f"Frames: {frame_count} | FPS: {fps:.2f} | "
            f"Resolution: {width}x{height}"
        )

        cap.release()
