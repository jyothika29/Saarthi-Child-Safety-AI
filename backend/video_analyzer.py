"""
Saraathi Child Safety AI - Uploaded Video Violence & Abnormal Activity Analyzer
=============================================================================
Analyzes user-uploaded video files (e.g., .mp4, .avi, .mov, .mkv, .webm) using
the trained ResNet18 + Spatio-Temporal LSTM ViolenceModel across sliding temporal
windows, combining:
1. Normalized ~20 FPS consecutive-frame motion energy & rapid-burst gating
   (suppresses calm seated/classroom scenes and static backgrounds).
2. Hard scene-cut detection (suppresses video-edit transitions that distort LSTM).
3. Temporal EMA smoothing + multi-window persistence filtering (distinguishes
   sustained fighting from isolated single-window false spikes).
4. Peak-violence evidence snapshot capture and per-segment timeline reporting.
"""

import gc
import os
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import torch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AIENGINE_DIR = PROJECT_ROOT / "AIengine"
if str(AIENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(AIENGINE_DIR))

from violence_model import ViolenceModel  # noqa: E402

DEFAULT_CHECKPOINT = AIENGINE_DIR / "violence_model_improved_best.pth"
NUM_FRAMES = 16
IMG_SIZE = 112
DEFAULT_THRESHOLD = 0.54
MOTION_DIFF_THRESHOLD = 1.5     # Normalized ~20fps consecutive frame mean pixel delta
BURST_PIXEL_PCT_THRESHOLD = 0.6 # Minimum % of pixels with delta > 20 in ~0.05s
SMOOTHING_ALPHA = 0.65          # EMA smoothing factor across consecutive windows
MAX_ANALYSIS_WINDOWS = 18 if os.getenv("RENDER") else 40

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 1, 3)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 1, 3)


def _frames_to_tensor(frames_uint8: list[np.ndarray]) -> torch.Tensor:
    """Converts a list of (H, W, 3) RGB uint8 frames to normalized [N, 3, H, W] tensor."""
    arr = np.stack(frames_uint8).astype(np.float32) / 255.0
    arr = (arr - IMAGENET_MEAN) / IMAGENET_STD
    arr = np.transpose(arr, (0, 3, 1, 2))
    return torch.from_numpy(np.ascontiguousarray(arr))

_model_lock = threading.Lock()
_cached_model: Optional[ViolenceModel] = None
_cached_device: Optional[torch.device] = None


def get_violence_model(checkpoint_path: Path = DEFAULT_CHECKPOINT) -> tuple[ViolenceModel, torch.device]:
    """Thread-safe lazy loader for the ResNet18 + LSTM ViolenceModel."""
    global _cached_model, _cached_device

    with _model_lock:
        if _cached_model is not None and _cached_device is not None:
            return _cached_model, _cached_device

        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        if device.type == "cpu":
            try:
                torch.set_num_threads(1)
                torch.set_num_interop_threads(1)
            except RuntimeError:
                pass
        if not checkpoint_path.exists():
            raise FileNotFoundError(f"Violence model checkpoint not found: {checkpoint_path}")

        model = ViolenceModel(pretrained_backbone=False).to(device)
        checkpoint = torch.load(checkpoint_path, map_location=device, weights_only=True)
        if "model_state_dict" in checkpoint:
            model.load_state_dict(checkpoint["model_state_dict"])
        else:
            model.load_state_dict(checkpoint)
        model.eval()
        del checkpoint
        gc.collect()

        _cached_model = model
        _cached_device = device
        return _cached_model, _cached_device


def _build_windows(total_frames: int, fps: float) -> list[tuple[int, int]]:
    """Builds dense sliding temporal window index ranges [start, end] across the video."""
    if total_frames <= 0:
        return []

    duration_sec = total_frames / max(1.0, fps)
    window_span = max(NUM_FRAMES, int(round(fps * 2.0)))
    if total_frames <= window_span:
        return [(0, total_frames - 1)]

    step_sec = 0.5 if duration_sec <= 20.0 else 0.75
    step = max(4, int(round(fps * step_sec)))
    max_start = total_frames - window_span
    starts = list(range(0, max_start + 1, step))
    if starts[-1] != max_start:
        starts.append(max_start)

    if len(starts) > MAX_ANALYSIS_WINDOWS - 1:
        sampled_positions = np.linspace(0, len(starts) - 1, MAX_ANALYSIS_WINDOWS - 1, dtype=int)
        starts = [starts[i] for i in sampled_positions]

    windows = [(s, min(total_frames - 1, s + window_span - 1)) for s in starts]

    # For short clips (<= 8s), also evaluate the full clip uniformly (matches RWF-2000 training)
    if 2.2 < duration_sec <= 8.0:
        windows.append((0, total_frames - 1))

    return windows


def _compute_window_motion_metrics(
    gray_frames: list[np.ndarray],
    start_idx: int,
    end_idx: int,
    effective_fps: float,
) -> dict:
    """
    Computes normalized ~20 FPS consecutive-frame motion energy, rapid-burst pixel
    fraction, and hard scene-cut detection inside [start_idx, end_idx].
    """
    motion_step = max(1, int(round(effective_fps / 20.0)))
    if end_idx - start_idx < motion_step:
        return {
            "motion_level": 0.0,
            "burst_pct": 0.0,
            "max_step_diff": 0.0,
            "scene_cut": False,
        }

    diffs = []
    bursts = []
    for idx in range(start_idx + motion_step, end_idx + 1, motion_step):
        prev_g = gray_frames[idx - motion_step]
        curr_g = gray_frames[idx]
        abs_d = cv2.absdiff(curr_g, prev_g)
        diffs.append(float(np.mean(abs_d)))
        bursts.append(float(np.mean(abs_d > 20)) * 100.0)

    if not diffs:
        return {
            "motion_level": 0.0,
            "burst_pct": 0.0,
            "max_step_diff": 0.0,
            "scene_cut": False,
        }

    mean_diff = float(np.mean(diffs))
    median_diff = float(np.median(diffs))
    max_diff = float(np.max(diffs))
    mean_burst = float(np.mean(bursts))

    # Detect abrupt video cut/edit (large single-frame jump vs surrounding frames)
    scene_cut = bool(max_diff > 22.0 and max_diff > 4.5 * max(0.5, median_diff))

    return {
        "motion_level": round(mean_diff, 2),
        "burst_pct": round(mean_burst, 2),
        "max_step_diff": round(max_diff, 2),
        "scene_cut": scene_cut,
    }


def _save_evidence_snapshot(
    frame_bgr: np.ndarray,
    snapshots_dir: Path,
    confidence: float,
    start_sec: float,
    end_sec: float,
    filename_label: str,
) -> tuple[str, Path]:
    """Annotates and saves the peak violence frame as a JPEG evidence snapshot."""
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    annotated = frame_bgr.copy()
    h, w = annotated.shape[:2]

    # Top red alert banner
    overlay = annotated.copy()
    cv2.rectangle(overlay, (0, 0), (w, 46), (20, 20, 180), -1)
    cv2.addWeighted(overlay, 0.78, annotated, 0.22, 0, annotated)

    pct = int(round(confidence * 100))
    header_txt = f"VIOLENCE / ABNORMAL ACTIVITY DETECTED ({pct}%)"
    cv2.putText(
        annotated,
        header_txt,
        (14, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        min(0.68, max(0.42, w / 950.0)),
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )

    # Bottom metadata bar
    overlay_bot = annotated.copy()
    cv2.rectangle(overlay_bot, (0, h - 34), (w, h), (15, 20, 30), -1)
    cv2.addWeighted(overlay_bot, 0.78, annotated, 0.22, 0, annotated)
    safe_label = filename_label[:40]
    bot_txt = f"Source: {safe_label} | Window: {start_sec:.1f}s - {end_sec:.1f}s"
    cv2.putText(
        annotated,
        bot_txt,
        (12, h - 11),
        cv2.FONT_HERSHEY_SIMPLEX,
        min(0.50, max(0.36, w / 1200.0)),
        (0, 242, 254),
        1,
        cv2.LINE_AA,
    )

    out_name = f"video_violence_{int(time.time())}_{secrets.token_hex(4)}.jpg"
    out_path = snapshots_dir / out_name
    cv2.imwrite(str(out_path), annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    return f"/snapshots/{out_name}", out_path


def analyze_video_file(
    video_path: Path,
    snapshots_dir: Path,
    threshold: float = DEFAULT_THRESHOLD,
    original_filename: str = "uploaded_video.mp4",
    checkpoint_path: Path = DEFAULT_CHECKPOINT,
) -> dict:
    """
    Runs spatio-temporal violence detection on an uploaded video file.

    Applies normalized 20fps motion energy + rapid-burst gating, hard scene-cut
    filtering, temporal EMA smoothing, and consecutive-window persistence so
    calm classroom/play footage does not false-trigger while real violence is flagged.
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        raise ValueError("Could not open uploaded video file. Ensure it is a valid video format.")

    rgb_frames_uint8: list[np.ndarray] = []
    gray_frames: list[np.ndarray] = []
    preview_frames: dict[int, np.ndarray] = {}

    try:
        raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        fps = raw_fps if 1.0 <= raw_fps <= 120.0 else 25.0

        # Cap stored frames for very long videos while preserving smooth ~20+ fps motion sampling
        reported_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        sample_every = 1
        if reported_frames > 900:
            sample_every = max(1, reported_frames // 750)

        raw_idx = 0
        kept_idx = 0
        preview_stride = max(1, int(round((fps / sample_every) * 1.0)))

        while True:
            ret, frame = cap.read()
            if not ret or frame is None:
                break

            if raw_idx % sample_every == 0:
                small_bgr = cv2.resize(frame, (IMG_SIZE, IMG_SIZE))
                rgb_frames_uint8.append(cv2.cvtColor(small_bgr, cv2.COLOR_BGR2RGB))
                gray_small = cv2.cvtColor(cv2.resize(frame, (160, 120)), cv2.COLOR_BGR2GRAY)
                gray_frames.append(gray_small)

                if kept_idx % preview_stride == 0 or kept_idx == 0:
                    h, w = frame.shape[:2]
                    if w > 640:
                        scale = 640.0 / w
                        preview_frames[kept_idx] = cv2.resize(frame, (640, int(round(h * scale))))
                    else:
                        preview_frames[kept_idx] = frame.copy()

                kept_idx += 1
            raw_idx += 1
    finally:
        cap.release()

    total_kept = len(rgb_frames_uint8)
    if total_kept == 0:
        raise ValueError("Uploaded video contains no readable frames.")

    effective_fps = fps / max(1, sample_every)
    duration_seconds = round(raw_idx / fps, 2) if raw_idx > 0 else round(total_kept / effective_fps, 2)

    windows = _build_windows(total_kept, effective_fps)
    model, device = get_violence_model(checkpoint_path)

    window_sampled_indices = []
    window_meta = []

    for start_idx, end_idx in windows:
        sampled_indices = np.linspace(start_idx, end_idx, NUM_FRAMES, dtype=int)
        motion_info = _compute_window_motion_metrics(gray_frames, start_idx, end_idx, effective_fps)

        window_sampled_indices.append(sampled_indices)
        window_meta.append({
            "start_idx": int(start_idx),
            "end_idx": int(end_idx),
            "mid_idx": int((start_idx + end_idx) // 2),
            "start_sec": round(start_idx / effective_fps, 2),
            "end_sec": round(end_idx / effective_fps, 2),
            **motion_info,
        })

    # Deduplicate frame feature extraction across overlapping windows and process
    # ResNet18 in small 4-frame micro-batches to minimize peak RAM on free 512MB hosts.
    unique_indices = sorted({int(idx) for s_idx in window_sampled_indices for idx in s_idx})
    frame_features: dict[int, torch.Tensor] = {}

    with torch.inference_mode():
        feat_chunk_size = 4
        for i in range(0, len(unique_indices), feat_chunk_size):
            chunk_ids = unique_indices[i : i + feat_chunk_size]
            imgs = _frames_to_tensor([rgb_frames_uint8[idx] for idx in chunk_ids]).to(device)
            feats = model.feature_extractor(imgs).flatten(1).cpu()
            for idx, feat in zip(chunk_ids, feats):
                frame_features[idx] = feat
            del imgs, feats

    # Free raw frame buffers before LSTM classification
    del rgb_frames_uint8, gray_frames
    gc.collect()

    raw_probs: list[float] = []
    with torch.inference_mode():
        for s_idx in window_sampled_indices:
            seq_feat = torch.stack([frame_features[int(idx)] for idx in s_idx]).unsqueeze(0).to(device)
            _, (hidden, _) = model.lstm(seq_feat)
            logits = model.classifier(hidden[-1])
            prob = torch.softmax(logits, dim=1)[0, 1].item()
            raw_probs.append(float(prob))
            del seq_feat, hidden, logits

    del frame_features
    gc.collect()

    # Apply motion gating, scene-cut gating, and temporal EMA smoothing
    timeline = []
    smoothed_prob = None
    consecutive_hits = 0
    max_consecutive_hits = 0

    for meta, raw_p in zip(window_meta, raw_probs):
        low_motion = (
            meta["motion_level"] < MOTION_DIFF_THRESHOLD
            or meta["burst_pct"] < BURST_PIXEL_PCT_THRESHOLD
        )
        scene_cut = meta["scene_cut"]
        motion_gated = low_motion or scene_cut

        gated_prob = min(raw_p, 0.15) if motion_gated else raw_p

        if smoothed_prob is None:
            smoothed_prob = gated_prob
        else:
            smoothed_prob = SMOOTHING_ALPHA * gated_prob + (1.0 - SMOOTHING_ALPHA) * smoothed_prob

        is_violent = smoothed_prob >= threshold and not motion_gated
        if is_violent:
            consecutive_hits += 1
            max_consecutive_hits = max(max_consecutive_hits, consecutive_hits)
        else:
            consecutive_hits = 0

        timeline.append({
            "window_index": len(timeline) + 1,
            "start_time_sec": meta["start_sec"],
            "end_time_sec": meta["end_sec"],
            "raw_probability": round(raw_p, 4),
            "fight_probability": round(smoothed_prob, 4),
            "motion_level": meta["motion_level"],
            "burst_pct": meta["burst_pct"],
            "scene_cut": scene_cut,
            "motion_gated": motion_gated,
            "violent": is_violent,
            "mid_idx": meta["mid_idx"],
        })

    # Persistence filter: short clips (<= 8s) require >= 2 consecutive smoothed windows
    # (or 1 if total windows == 1); longer videos require >= 3 consecutive smoothed windows.
    if len(timeline) <= 1:
        persistence_required = 1
    elif duration_seconds <= 8.0:
        persistence_required = 2
    else:
        persistence_required = 3

    violent_windows = [w for w in timeline if w["violent"]]
    violence_detected = max_consecutive_hits >= persistence_required

    peak_item = max(timeline, key=lambda w: w["fight_probability"])
    peak_confidence = float(peak_item["fight_probability"])
    avg_confidence = float(np.mean([w["fight_probability"] for w in timeline]))

    snapshot_url: Optional[str] = None
    snapshot_path: Optional[Path] = None

    if violence_detected and preview_frames:
        target_idx = peak_item["mid_idx"]
        nearest_key = min(preview_frames.keys(), key=lambda k: abs(k - target_idx))
        snapshot_url, snapshot_path = _save_evidence_snapshot(
            frame_bgr=preview_frames[nearest_key],
            snapshots_dir=snapshots_dir,
            confidence=peak_confidence,
            start_sec=peak_item["start_time_sec"],
            end_sec=peak_item["end_time_sec"],
            filename_label=original_filename,
        )

    clean_timeline = [
        {k: v for k, v in item.items() if k != "mid_idx"}
        for item in timeline
    ]

    return {
        "filename": original_filename,
        "violence_detected": violence_detected,
        "peak_confidence": round(peak_confidence, 4),
        "average_confidence": round(avg_confidence, 4),
        "threshold": round(float(threshold), 3),
        "persistence_required": persistence_required,
        "max_consecutive_violent_windows": max_consecutive_hits,
        "duration_seconds": duration_seconds,
        "fps": round(fps, 2),
        "total_frames": raw_idx,
        "windows_analyzed": len(clean_timeline),
        "violent_windows_count": len(violent_windows),
        "peak_window": {
            "start_time_sec": peak_item["start_time_sec"],
            "end_time_sec": peak_item["end_time_sec"],
            "fight_probability": peak_item["fight_probability"],
        },
        "timeline": clean_timeline,
        "snapshot_url": snapshot_url,
        "snapshot_path": str(snapshot_path) if snapshot_path else None,
        "device": str(device),
    }
