"""
Saraathi Child Safety AI - High-Performance Real-Time Violence Detection Engine
---------------------------------------------------------------------------------
Optimized Features:
1. Temporal Striding: 16 frames sampled across a 2.5-3.0 second buffer to match
   the temporal distribution of the RWF-2000 training dataset.
2. Motion Energy Gating: Filters out static postures (sitting, resting, typing)
   before LSTM inference, preventing false alarms on zero-motion scenes.
3. Asynchronous Threaded Backend Dispatch: Prevents live video lag or hanging
   when the FastAPI backend is restarting, offline, or slow.
4. GPU-accelerated tensor pipeline (CUDA) with fallback to CPU.
5. Calibrated decision threshold (0.60) and multi-window persistence filter
   to distinguish sustained violence from normal high-energy child play.
6. Real-time playback pacing & optional video loop for recorded video testing.
7. Embedded MJPEG Web Streaming Server (port 8001) for direct live feed viewing
   in the React web dashboard (/video_feed and /stream_health).
"""

import argparse
import collections
import concurrent.futures
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import requests
import torch
import torchvision.transforms as transforms
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from violence_model import ViolenceModel


# ---------------------------------------------------------------------------
# DEFAULT CONFIGURATION
# ---------------------------------------------------------------------------
DEFAULT_CHECKPOINT = Path("AIengine/violence_model_improved_best.pth")
DEFAULT_API_URL = "http://127.0.0.1:8000"
DEFAULT_CAMERA_ID = "camera_01"

STREAM_HOST = "127.0.0.1"
STREAM_PORT = 8001
JPEG_QUALITY = 75

NUM_FRAMES = 16
IMG_SIZE = 112
FRAME_STRIDE = 4               # Collect frame every 4 raw frames (~2.5 sec buffer at 25-30 FPS)
PROB_THRESHOLD = 0.60          # Calibrated threshold based on tuning table
PERSISTENCE_COUNT = 3          # Must exceed threshold N consecutive inference windows
SMOOTHING_ALPHA = 0.35         # Exponential moving average factor
MOTION_DIFF_THRESHOLD = 2.0    # Minimum average pixel difference for motion activity
EVENT_COOLDOWN_SECONDS = 8.0   # Prevent alert spam
HEARTBEAT_INTERVAL_SECONDS = 10.0


# ---------------------------------------------------------------------------
# IMAGE TRANSFORMS
# ---------------------------------------------------------------------------
TRANSFORM = transforms.Compose([
    transforms.ToPILImage(),
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=[0.485, 0.456, 0.406],
        std=[0.229, 0.224, 0.225]
    ),
])


# ---------------------------------------------------------------------------
# FASTAPI MJPEG STREAMING SERVER
# ---------------------------------------------------------------------------
stream_app = FastAPI(title="Saraathi Violence Camera Stream")

stream_app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

latest_jpeg_bytes = None
frame_lock = threading.Lock()


def generate_mjpeg_stream():
    """Generates continuous MJPEG multipart stream from latest annotated frame."""
    while True:
        with frame_lock:
            frame_bytes = latest_jpeg_bytes

        if frame_bytes is None:
            time.sleep(0.04)
            continue

        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            b"Cache-Control: no-cache\r\n\r\n"
            + frame_bytes
            + b"\r\n"
        )
        time.sleep(0.033)


@stream_app.get("/")
def stream_home():
    return {
        "service": "Saraathi Violence Detection Stream",
        "video_url": "/video_feed",
        "health_url": "/stream_health",
    }


@stream_app.get("/video_feed")
def video_feed():
    return StreamingResponse(
        generate_mjpeg_stream(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache"},
    )


@stream_app.get("/stream_health")
def stream_health():
    with frame_lock:
        ready = latest_jpeg_bytes is not None

    return {
        "service": "Saraathi Violence Detector",
        "stream_ready": ready,
        "camera_id": DEFAULT_CAMERA_ID,
    }


def start_stream_server(host=STREAM_HOST, port=STREAM_PORT):
    uvicorn.run(
        stream_app,
        host=host,
        port=port,
        log_level="warning",
    )


class ViolenceDetector:
    def __init__(
        self,
        checkpoint_path: Path = DEFAULT_CHECKPOINT,
        api_url: str = DEFAULT_API_URL,
        camera_id: str = DEFAULT_CAMERA_ID,
        threshold: float = PROB_THRESHOLD,
        persistence_needed: int = PERSISTENCE_COUNT,
        stride: int = FRAME_STRIDE,
        device: str = None,
        headless: bool = False,
        loop: bool = True,
        enable_web_stream: bool = True,
    ):
        global DEFAULT_CAMERA_ID
        DEFAULT_CAMERA_ID = camera_id

        self.api_url = api_url.rstrip("/")
        self.camera_id = camera_id
        self.threshold = threshold
        self.persistence_needed = persistence_needed
        self.stride = stride
        self.headless = headless
        self.loop = loop
        self.enable_web_stream = enable_web_stream

        # Thread pool for asynchronous backend reporting
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        self.backend_online = None

        # Device selection: prefer CUDA if available
        if device:
            self.device = torch.device(device)
        else:
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

        print(f"[INIT] Violence Detector initialized on device: {self.device}")
        self.model = ViolenceModel().to(self.device)

        if not Path(checkpoint_path).exists():
            raise FileNotFoundError(f"Model checkpoint not found: {checkpoint_path}")

        checkpoint = torch.load(checkpoint_path, map_location=self.device, weights_only=True)
        if "model_state_dict" in checkpoint:
            self.model.load_state_dict(checkpoint["model_state_dict"])
        else:
            self.model.load_state_dict(checkpoint)
        self.model.eval()
        print(f"[INIT] Loaded model weights: {checkpoint_path}")

        # Sliding window buffer of transformed frames for model sequence
        self.frame_buffer = collections.deque(maxlen=NUM_FRAMES)
        self.prev_gray_frame = None

        # State tracking
        self.smoothed_prob = 0.0
        self.raw_prob = 0.0
        self.motion_level = 0.0
        self.consecutive_violations = 0
        self.is_violence_active = False

        # Timers
        self.last_event_time = 0.0
        self.last_heartbeat_time = 0.0

    def _async_post_event(self, payload: dict):
        """Worker function executed in background thread."""
        try:
            resp = requests.post(f"{self.api_url}/events", json=payload, timeout=2.0)
            if resp.status_code == 200:
                print(f"[ALERT] Saved event to backend: {payload['event_type']} ({payload['confidence']})")
                self.backend_online = True
            else:
                self.backend_online = False
        except Exception:
            self.backend_online = False

    def _async_post_heartbeat(self):
        """Worker function for camera heartbeat."""
        try:
            resp = requests.post(
                f"{self.api_url}/camera/heartbeat",
                json={"camera_id": self.camera_id},
                timeout=1.5
            )
            self.backend_online = (resp.status_code == 200)
        except Exception:
            self.backend_online = False

    def send_detection_event(self, confidence: float):
        """Asynchronously dispatches event without blocking the live video loop."""
        now = datetime.now(timezone.utc).isoformat()
        payload = {
            "event_type": "violence_detected",
            "camera_id": self.camera_id,
            "confidence": round(float(confidence), 3),
            "timestamp": now,
            "review_status": "pending_review",
        }
        self.executor.submit(self._async_post_event, payload)

    def send_heartbeat(self):
        """Asynchronously dispatches heartbeat without blocking."""
        self.executor.submit(self._async_post_heartbeat)

    def compute_motion_energy(self, frame_bgr: np.ndarray) -> float:
        """Calculates inter-frame pixel delta on a downscaled grayscale frame."""
        small_gray = cv2.cvtColor(cv2.resize(frame_bgr, (160, 120)), cv2.COLOR_BGR2GRAY)
        if self.prev_gray_frame is None:
            self.prev_gray_frame = small_gray
            return 0.0

        diff = cv2.absdiff(small_gray, self.prev_gray_frame)
        self.prev_gray_frame = small_gray
        return float(np.mean(diff))

    def process_frame(self, frame_bgr: np.ndarray, frame_idx: int):
        """
        Ingests a frame. Samples sequence every self.stride frames.
        Applies motion gating: if scene is static, suppresses false alarms.
        """
        # 1. Calculate motion level
        self.motion_level = self.compute_motion_energy(frame_bgr)

        # 2. Append to temporal sequence buffer every N frames
        if frame_idx % self.stride == 0:
            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            tensor_frame = TRANSFORM(frame_rgb)
            self.frame_buffer.append(tensor_frame)

            # 3. Perform inference once the 16-frame window is full
            if len(self.frame_buffer) == NUM_FRAMES:
                # If motion is below threshold (person sitting, standing still, scene static)
                if self.motion_level < MOTION_DIFF_THRESHOLD:
                    self.raw_prob = 0.05
                else:
                    input_tensor = torch.stack(list(self.frame_buffer)).unsqueeze(0).to(self.device)
                    with torch.no_grad():
                        logits = self.model(input_tensor)
                        probs = torch.softmax(logits, dim=1)
                        self.raw_prob = probs[0, 1].item()

                # Exponential smoothing
                if self.smoothed_prob == 0.0:
                    self.smoothed_prob = self.raw_prob
                else:
                    self.smoothed_prob = (
                        SMOOTHING_ALPHA * self.raw_prob + (1.0 - SMOOTHING_ALPHA) * self.smoothed_prob
                    )

                # Temporal persistence filter
                if self.smoothed_prob >= self.threshold:
                    self.consecutive_violations += 1
                else:
                    self.consecutive_violations = max(0, self.consecutive_violations - 1)

                if self.consecutive_violations >= self.persistence_needed:
                    self.is_violence_active = True
                    curr_time = time.monotonic()
                    if curr_time - self.last_event_time >= EVENT_COOLDOWN_SECONDS:
                        self.send_detection_event(self.smoothed_prob)
                        self.last_event_time = curr_time
                else:
                    if self.consecutive_violations == 0:
                        self.is_violence_active = False

        return self.is_violence_active, self.smoothed_prob, self.raw_prob

    def draw_overlay(self, frame_bgr: np.ndarray, fps: float) -> np.ndarray:
        """Renders HUD with indicators, probability bars, motion status, and FPS."""
        out = frame_bgr.copy()
        h, w = out.shape[:2]

        # Top banner
        status_color = (0, 0, 220) if self.is_violence_active else (40, 180, 40)
        status_text = "ALERT: VIOLENCE / FIGHT DETECTED" if self.is_violence_active else "STATUS: NORMAL / CHILD PLAY"

        overlay = out.copy()
        cv2.rectangle(overlay, (0, 0), (w, 52), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.75, out, 0.25, 0, out)

        cv2.circle(out, (22, 26), 10, status_color, -1)
        cv2.putText(
            out,
            status_text,
            (42, 33),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )

        # FPS meter on top right
        cv2.putText(
            out,
            f"FPS: {fps:.1f}",
            (w - 110, 33),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (0, 255, 255),
            2,
            cv2.LINE_AA,
        )

        # Bottom banner for metrics
        cv2.rectangle(overlay, (0, h - 52), (w, h), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.75, out, 0.25, 0, out)

        prob_pct = int(self.smoothed_prob * 100)
        motion_status = "Active" if self.motion_level >= MOTION_DIFF_THRESHOLD else "Still"
        backend_status = "Online" if self.backend_online is True else ("Offline" if self.backend_online is False else "Connecting")

        metrics_label = (
            f"Fight Prob: {prob_pct}% (Raw: {int(self.raw_prob * 100)}%) | "
            f"Motion: {motion_status} ({self.motion_level:.1f}) | API: {backend_status}"
        )
        cv2.putText(
            out,
            metrics_label,
            (15, h - 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (240, 240, 240),
            1,
            cv2.LINE_AA,
        )

        # Progress bar on bottom right
        bar_x = w - 190
        bar_y = h - 34
        bar_w = 175
        bar_h = 14
        cv2.rectangle(out, (bar_x, bar_y), (bar_x + bar_w, bar_y + bar_h), (80, 80, 80), 1)
        fill_w = int(bar_w * min(1.0, self.smoothed_prob))
        cv2.rectangle(out, (bar_x, bar_y), (bar_x + fill_w, bar_y + bar_h), status_color, -1)

        # Threshold marker
        thresh_x = int(bar_x + bar_w * self.threshold)
        cv2.line(out, (thresh_x, bar_y - 2), (thresh_x, bar_y + bar_h + 2), (0, 255, 255), 2)

        return out

    def run_stream(self, source):
        """Runs the real-time processing loop with web streaming and pacing."""
        global latest_jpeg_bytes

        if self.enable_web_stream:
            print(f"[STREAM] Starting web stream server on http://{STREAM_HOST}:{STREAM_PORT} ...")
            server_thread = threading.Thread(
                target=start_stream_server,
                daemon=True,
                name="StreamServerThread"
            )
            server_thread.start()
            print(f"[STREAM] Live browser stream available at: http://{STREAM_HOST}:{STREAM_PORT}/video_feed")

        is_webcam = str(source).isdigit()
        print(f"[RUN] Opening video stream: {source} (Webcam: {is_webcam})")
        cap = cv2.VideoCapture(int(source) if is_webcam else str(source))

        if not cap.isOpened():
            raise RuntimeError(f"Could not open video source: {source}")

        video_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        if video_fps <= 0 or video_fps > 120:
            video_fps = 30.0
        frame_interval = 1.0 / video_fps

        if is_webcam:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, 30)

        frame_idx = 0
        fps_start = time.monotonic()
        fps_frames = 0
        fps = video_fps

        try:
            while True:
                cycle_start = time.monotonic()

                ret, frame = cap.read()
                if not ret:
                    if not is_webcam and self.loop:
                        # Replay video in loop so the stream stays active
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ret, frame = cap.read()
                        if not ret:
                            break
                    else:
                        print("[INFO] Video ended or stream unavailable.")
                        break

                curr_time = time.monotonic()
                frame_idx += 1
                fps_frames += 1

                if curr_time - fps_start >= 1.0:
                    fps = fps_frames / (curr_time - fps_start)
                    fps_frames = 0
                    fps_start = curr_time

                # Heartbeat check
                if curr_time - self.last_heartbeat_time >= HEARTBEAT_INTERVAL_SECONDS:
                    self.send_heartbeat()
                    self.last_heartbeat_time = curr_time

                # Process frame
                self.process_frame(frame, frame_idx)
                annotated = self.draw_overlay(frame, fps)

                # Update JPEG buffer for web browser stream
                if self.enable_web_stream:
                    encoded, jpeg = cv2.imencode(
                        ".jpg",
                        annotated,
                        [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY]
                    )
                    if encoded:
                        with frame_lock:
                            latest_jpeg_bytes = jpeg.tobytes()

                if not self.headless:
                    cv2.imshow("Saraathi - Violence & Abusive Behaviour Detection", annotated)

                    # Pacing calculation for realistic playback speed (normal video timing)
                    if not is_webcam:
                        elapsed = time.monotonic() - cycle_start
                        delay_ms = max(1, int((frame_interval - elapsed) * 1000))
                    else:
                        delay_ms = 1

                    key = cv2.waitKey(delay_ms) & 0xFF
                    if key == ord("q"):
                        print("[INFO] Stopping detection loop.")
                        break

        finally:
            cap.release()
            if not self.headless:
                cv2.destroyAllWindows()
            self.executor.shutdown(wait=False)
            print("[INFO] Resources released successfully.")


def main():
    parser = argparse.ArgumentParser(description="Saraathi AI - Violence Detection Engine")
    parser.add_argument("--source", default="0", help="Video source (0 for webcam or path to .avi/.mp4)")
    parser.add_argument("--checkpoint", default=str(DEFAULT_CHECKPOINT), help="Model weights path")
    parser.add_argument("--threshold", type=float, default=PROB_THRESHOLD, help="Fight probability threshold (default: 0.60)")
    parser.add_argument("--persistence", type=int, default=PERSISTENCE_COUNT, help="Consecutive violation windows (default: 3)")
    parser.add_argument("--stride", type=int, default=FRAME_STRIDE, help="Frame sampling stride (default: 4)")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="FastAPI backend URL")
    parser.add_argument("--camera-id", default=DEFAULT_CAMERA_ID, help="Camera identifier")
    parser.add_argument("--headless", action="store_true", help="Run without cv2.imshow GUI window")
    parser.add_argument("--no-loop", action="store_true", help="Do not loop video files")
    parser.add_argument("--no-stream", action="store_true", help="Disable web MJPEG streaming on port 8001")
    args = parser.parse_args()

    detector = ViolenceDetector(
        checkpoint_path=Path(args.checkpoint),
        api_url=args.api_url,
        camera_id=args.camera_id,
        threshold=args.threshold,
        persistence_needed=args.persistence,
        stride=args.stride,
        headless=args.headless,
        loop=not args.no_loop,
        enable_web_stream=not args.no_stream,
    )

    detector.run_stream(args.source)


if __name__ == "__main__":
    main()
