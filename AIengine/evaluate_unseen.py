"""
Saraathi Child Safety AI - Unseen Video Evaluation Pipeline
------------------------------------------------------------
Evaluates the trained Violence Detection model on unseen videos:
- Evaluates individual video files or entire directories.
- Applies temporal smoothing & persistence filtering to distinguish
  brief child play roughness from sustained fighting.
- Outputs classification predictions, fight probabilities, and timeline segments.
- Optionally renders annotated output videos with visual analytics.
"""

import argparse
from pathlib import Path
import cv2
import numpy as np
import torch
import torchvision.transforms as transforms
from violence_model import ViolenceModel


NUM_FRAMES = 16
IMG_SIZE = 112

TRANSFORM = transforms.Compose([
    transforms.ToPILImage(),
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=[0.485, 0.456, 0.406],
        std=[0.229, 0.224, 0.225]
    ),
])


def load_model(checkpoint_path: Path, device: torch.device):
    model = ViolenceModel().to(device)
    checkpoint = torch.load(checkpoint_path, map_location=device, weights_only=True)
    if "model_state_dict" in checkpoint:
        model.load_state_dict(checkpoint["model_state_dict"])
    else:
        model.load_state_dict(checkpoint)
    model.eval()
    return model


def evaluate_video(
    video_path: Path,
    model: torch.nn.Module,
    device: torch.device,
    threshold: float = 0.52,
    persistence: int = 3,
    output_annotated: Path = None,
):
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"[ERROR] Cannot open: {video_path}")
        return None

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration_sec = total_frames / fps if total_frames > 0 else 0.0

    frames_bgr = []
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        frames_bgr.append(frame)
    cap.release()

    if len(frames_bgr) < NUM_FRAMES:
        print(f"[WARN] Video too short ({len(frames_bgr)} frames): {video_path}")
        return None

    writer = None
    if output_annotated:
        output_annotated.parent.mkdir(parents=True, exist_ok=True)
        h, w = frames_bgr[0].shape[:2]
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(output_annotated), fourcc, fps, (w, h))

    # Sliding window inference
    smoothed_prob = 0.0
    consecutive_violations = 0
    probabilities = []
    violence_frames = []
    buffer = []

    # Slide window with step 2
    step = 2
    for i, frame in enumerate(frames_bgr):
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        tensor_frame = TRANSFORM(frame_rgb)
        buffer.append(tensor_frame)
        if len(buffer) > NUM_FRAMES:
            buffer.pop(0)

        raw_prob = 0.0
        if len(buffer) == NUM_FRAMES and (i % step == 0):
            inp = torch.stack(buffer).unsqueeze(0).to(device)
            with torch.no_grad():
                logits = model(inp)
                probs = torch.softmax(logits, dim=1)
                raw_prob = probs[0, 1].item()

            if smoothed_prob == 0.0:
                smoothed_prob = raw_prob
            else:
                smoothed_prob = 0.4 * raw_prob + 0.6 * smoothed_prob

            if smoothed_prob >= threshold:
                consecutive_violations += 1
            else:
                consecutive_violations = max(0, consecutive_violations - 1)

        is_violent = consecutive_violations >= persistence
        if is_violent:
            violence_frames.append(i)
        probabilities.append(smoothed_prob)

        if writer:
            annotated = frame.copy()
            h, w = annotated.shape[:2]
            color = (0, 0, 220) if is_violent else (40, 180, 40)
            text = "ALERT: VIOLENCE" if is_violent else "NORMAL / PLAY"

            cv2.rectangle(annotated, (0, 0), (w, 40), (20, 20, 20), -1)
            cv2.circle(annotated, (20, 20), 8, color, -1)
            cv2.putText(annotated, text, (40, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.putText(
                annotated,
                f"Prob: {int(smoothed_prob * 100)}%",
                (w - 140, 26),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (255, 255, 255),
                1,
            )
            writer.write(annotated)

    if writer:
        writer.release()

    max_prob = float(np.max(probabilities)) if probabilities else 0.0
    mean_prob = float(np.mean(probabilities)) if probabilities else 0.0
    violent_fraction = len(violence_frames) / max(1, len(frames_bgr))
    predicted_label = 1 if (len(violence_frames) > 0 or max_prob >= threshold) else 0

    return {
        "file": video_path.name,
        "path": str(video_path),
        "duration_sec": round(duration_sec, 2),
        "total_frames": len(frames_bgr),
        "max_probability": round(max_prob, 4),
        "mean_probability": round(mean_prob, 4),
        "violent_frames_count": len(violence_frames),
        "violent_duration_ratio": round(violent_fraction, 3),
        "predicted": "Fight / Violence" if predicted_label == 1 else "Normal / NonFight",
    }


def main():
    parser = argparse.ArgumentParser(description="Evaluate Violence Detection on unseen videos")
    parser.add_argument("--source", required=True, help="Path to video file (.avi, .mp4) or directory")
    parser.add_argument("--checkpoint", default="AIengine/violence_model_improved_best.pth", help="Model weights")
    parser.add_argument("--threshold", type=float, default=0.52, help="Probability threshold")
    parser.add_argument("--persistence", type=int, default=3, help="Consecutive violation windows")
    parser.add_argument("--output-dir", default=None, help="Directory to save annotated videos")
    args = parser.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Device: {device}")
    model = load_model(Path(args.checkpoint), device)

    source_path = Path(args.source)
    if source_path.is_file():
        videos = [source_path]
    elif source_path.is_dir():
        videos = sorted(list(source_path.glob("*.avi")) + list(source_path.glob("*.mp4")))
    else:
        print(f"Error: source path {source_path} does not exist.")
        return

    print(f"Evaluating {len(videos)} video(s)...\n")
    results = []

    for vid in videos:
        out_vid = Path(args.output_dir) / f"annotated_{vid.name}" if args.output_dir else None
        res = evaluate_video(
            vid,
            model,
            device,
            threshold=args.threshold,
            persistence=args.persistence,
            output_annotated=out_vid,
        )
        if res:
            results.append(res)
            print(
                f"[{res['predicted']:<17}] {res['file']} | "
                f"Max Prob: {res['max_probability']:.2f} | "
                f"Mean Prob: {res['mean_probability']:.2f} | "
                f"Violent frames: {res['violent_frames_count']}/{res['total_frames']}"
            )

    print("\nEvaluation complete.")


if __name__ == "__main__":
    main()
