"""
Saraathi Child Safety AI - Unified Multi-Modal Safety Engine
=============================================================
Unified Real-Time Processing for:
1. Fire & Smoke Detection (YOLOv8 deep learning model)
2. Violence & Abusive Behaviour Detection (ResNet18 + LSTM action recognition)
3. MJPEG Video Stream Server (port 8001) for the React frontend
4. Automated dispatch to FastAPI backend (/events and /camera/heartbeat)
"""

import argparse
import base64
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
from huggingface_hub import hf_hub_download
from ultralytics import YOLO

try:
    from violence_model import ViolenceModel
except ImportError:
    from AIengine.violence_model import ViolenceModel


# ===========================================================================
# CONFIGURATION
# ===========================================================================
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_VIOLENCE_CHECKPOINT = BASE_DIR / "violence_model_improved_best.pth"
DEFAULT_API_URL = "http://127.0.0.1:8000"
DEFAULT_CAMERA_ID = "camera_01"

STREAM_HOST = "127.0.0.1"
STREAM_PORT = 8001
JPEG_QUALITY = 75

CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
CAMERA_FPS = 30

# YOLO Fire & Smoke settings
YOLO_CONF_THRESHOLD = 0.55
YOLO_INFERENCE_SIZE = 320
YOLO_EVERY_N_FRAMES = 3

# Violence & Abuse settings
VIOLENCE_NUM_FRAMES = 16
VIOLENCE_IMG_SIZE = 112
VIOLENCE_FRAME_STRIDE = 4             # ~2.5s sequence buffer at 25-30 FPS
VIOLENCE_PROB_THRESHOLD = 0.60
VIOLENCE_PERSISTENCE = 3
VIOLENCE_SMOOTHING_ALPHA = 0.35
MOTION_DIFF_THRESHOLD = 2.0

EVENT_COOLDOWN_SECONDS = 8.0
HEARTBEAT_INTERVAL_SECONDS = 10.0

# Face Detection & Child Attendance settings (YuNet + SFace)
YUNET_PATH = BASE_DIR.parent / "backend" / "models" / "face_detection_yunet_2023mar.onnx"
SFACE_PATH = BASE_DIR.parent / "backend" / "models" / "face_recognition_sface_2021dec.onnx"
KNOWN_FACES_DIR = BASE_DIR.parent / "backend" / "known_faces"

FACE_EVERY_N_FRAMES = 5
FACE_SIMILARITY_THRESHOLD = 0.363
ATTENDANCE_COOLDOWN_SECONDS = 30.0
UNKNOWN_PERSON_HAZARD_THRESHOLD = 10.0   # Trigger hazard when unknown person present for > 10 seconds
UNKNOWN_PERSON_COOLDOWN_SECONDS = 20.0


# ===========================================================================
# IMAGE TRANSFORMS FOR VIOLENCE MODEL
# ===========================================================================
VIOLENCE_TRANSFORM = transforms.Compose([
    transforms.ToPILImage(),
    transforms.Resize((VIOLENCE_IMG_SIZE, VIOLENCE_IMG_SIZE)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=[0.485, 0.456, 0.406],
        std=[0.229, 0.224, 0.225]
    ),
])


# ===========================================================================
# FASTAPI MJPEG STREAMING SERVER
# ===========================================================================
stream_app = FastAPI(title="Saraathi Unified Camera Stream")

stream_app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

latest_jpeg_bytes = None
frame_lock = threading.Lock()

# ---------------------------------------------------------------------------
# Multi-camera switch state
# Maps camera_id string -> physical device index (or path)
# camera_01 = device 0 (laptop built-in), camera_02 = device 1 (external USB webcam)
# camera_03 = device 2 (third camera if available), etc.
# ---------------------------------------------------------------------------
CAMERA_DEVICE_MAP: dict[str, int] = {
    "camera_01": 0,
    "camera_02": 1,
    "camera_03": 2,
}

# Shared state: which camera the detector should switch to next
# None = no pending switch, otherwise contains the target camera id
_pending_camera_switch: dict = {"camera_id": None, "device_index": None}
_switch_lock = threading.Lock()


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
        "service": "Saraathi Unified Safety Stream",
        "features": ["fire_detection", "smoke_detection", "violence_detection"],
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
        "service": "Saraathi Unified Safety Engine",
        "stream_ready": ready,
        "camera_id": DEFAULT_CAMERA_ID,
    }


@stream_app.post("/switch_camera")
def switch_camera(camera_id: str = "camera_01"):
    """
    Hot-swap the active camera device.
    camera_id must be one of: camera_01, camera_02, camera_03
    Maps to physical device indices defined in CAMERA_DEVICE_MAP.
    """
    if camera_id not in CAMERA_DEVICE_MAP:
        from fastapi import HTTPException as _HTTPException
        raise _HTTPException(
            status_code=400,
            detail=f"Unknown camera_id '{camera_id}'. Valid options: {list(CAMERA_DEVICE_MAP.keys())}",
        )

    device_index = CAMERA_DEVICE_MAP[camera_id]
    with _switch_lock:
        _pending_camera_switch["camera_id"] = camera_id
        _pending_camera_switch["device_index"] = device_index

    print(f"\x1b[36m[CAMERA SWITCH]\x1b[0m Requested switch to {camera_id} -> device index {device_index}")
    return {
        "status": "switching",
        "camera_id": camera_id,
        "device_index": device_index,
    }


def start_stream_server(host=STREAM_HOST, port=STREAM_PORT):
    uvicorn.run(
        stream_app,
        host=host,
        port=port,
        log_level="warning",
    )


class SyntheticCamera:
    """Fallback camera stream simulator when physical webcam is blocked by OS or shutter."""
    def __init__(self, width=640, height=480, fps=30):
        self.width = width
        self.height = height
        self.fps = fps
        self._frame_count = 0
        self._opened = True

    def isOpened(self):
        return self._opened

    def read(self):
        if not self._opened:
            return False, None
        self._frame_count += 1
        time.sleep(1.0 / self.fps)
        # Create dark blue-gray security camera backdrop
        frame = np.full((self.height, self.width, 3), (35, 30, 28), dtype=np.uint8)
        # Add subtle grid lines
        for y in range(0, self.height, 60):
            cv2.line(frame, (0, y), (self.width, y), (45, 40, 38), 1)
        for x in range(0, self.width, 80):
            cv2.line(frame, (x, 0), (x, self.height), (45, 40, 38), 1)
        # Add safety camera info
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cv2.putText(frame, "SAARTHI AI CHILD SAFETY - CAMERA FEED", (30, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 220, 255), 2)
        cv2.putText(frame, f"LIVE STANDBY | {now_str}", (30, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 180, 180), 1)
        cv2.putText(frame, "Monitoring: Fire, Smoke, Physical Safety & Attendance", (30, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (120, 200, 120), 1)
        cv2.putText(frame, "Webcam shutter closed / DirectShow busy", (30, self.height - 40), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (160, 160, 160), 1)
        # Small pulsating live indicator
        pulse = int(128 + 127 * np.sin(self._frame_count * 0.1))
        cv2.circle(frame, (self.width - 40, 45), 10, (0, pulse, 0), -1)
        return True, frame

    def release(self):
        self._opened = False

    def set(self, prop, val):
        return True

    def get(self, prop):
        if prop == cv2.CAP_PROP_FRAME_WIDTH:
            return self.width
        if prop == cv2.CAP_PROP_FRAME_HEIGHT:
            return self.height
        if prop == cv2.CAP_PROP_FPS:
            return self.fps
        return 0


# ===========================================================================
# UNIFIED MULTI-MODAL SAFETY DETECTOR
# ===========================================================================
class UnifiedSafetyDetector:
    def __init__(
        self,
        violence_checkpoint: Path = DEFAULT_VIOLENCE_CHECKPOINT,
        api_url: str = DEFAULT_API_URL,
        camera_id: str = DEFAULT_CAMERA_ID,
        device: str = None,
        headless: bool = False,
    ):
        global DEFAULT_CAMERA_ID
        DEFAULT_CAMERA_ID = camera_id

        self.api_url = api_url.rstrip("/")
        self.camera_id = camera_id
        self.headless = headless

        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=3)
        self.backend_online = None

        if device:
            self.device = torch.device(device)
        else:
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        print(f"[INIT] Unified AI Engine running on: {self.device}")

        # 1. Load Fire & Smoke YOLO model
        print("[INIT 1/2] Loading Fire & Smoke YOLO model...")
        local_weights = BASE_DIR / "fire_smoke_best.pt"
        if local_weights.exists():
            weights_path = str(local_weights)
            print(f"[OK] Using local YOLO weights: {local_weights.name}")
        else:
            weights_path = hf_hub_download(
                repo_id="rabahdev/fire-smoke-yolov8n",
                filename="best.pt",
            )
        self.yolo_model = YOLO(weights_path)
        if self.device.type == "cuda":
            self.yolo_model.to(self.device)
        print(f"[OK] YOLO model loaded: {self.yolo_model.names}")

        # 2. Load Violence & Abuse Model
        print("[INIT 2/3] Loading Violence & Abuse LSTM model...")
        self.violence_model = ViolenceModel().to(self.device)
        if not Path(violence_checkpoint).exists():
            raise FileNotFoundError(f"Model checkpoint not found: {violence_checkpoint}")

        ckpt = torch.load(violence_checkpoint, map_location=self.device, weights_only=True)
        if "model_state_dict" in ckpt:
            self.violence_model.load_state_dict(ckpt["model_state_dict"])
        else:
            self.violence_model.load_state_dict(ckpt)
        self.violence_model.eval()
        print(f"[OK] Violence model loaded: {violence_checkpoint}")

        # 3. Load YuNet Face Detector & SFace Recognition
        print("[INIT 3/3] Loading YuNet Face Detector & SFace Recognition...")
        self.face_detector = None
        self.face_recognizer = None
        self.known_face_features = {}
        if YUNET_PATH.exists() and SFACE_PATH.exists():
            try:
                self.face_detector = cv2.FaceDetectorYN.create(
                    str(YUNET_PATH), "", (320, 320), 0.60, 0.3, 5000
                )
                self.face_recognizer = cv2.FaceRecognizerSF.create(str(SFACE_PATH), "")
                self.known_face_features = self._load_known_faces()
                self.last_face_reload_time = time.monotonic()
                print(f"[OK] Face Recognition active! Enrolled profiles: {list(self.known_face_features.keys())}")
            except Exception as e:
                self.last_face_reload_time = time.monotonic()
                print(f"[WARN] Could not initialize Face models: {e}")
        else:
            self.last_face_reload_time = time.monotonic()
            print(f"[WARN] Face models not found at {YUNET_PATH}")

        # State tracking
        self.violence_buffer = collections.deque(maxlen=VIOLENCE_NUM_FRAMES)
        self.prev_gray_frame = None

        self.smoothed_prob = 0.0
        self.raw_prob = 0.0
        self.motion_level = 0.0
        self.consecutive_violations = 0
        self.is_violence_active = False
        self.is_fallback_mode = False
        self.source_desc = "Initializing"

        self.active_yolo_detections = []  # [(box, label, conf)]
        self.active_face_detections = []  # [(coords, label, conf, is_known)]
        self.attendance_logged_today = set()
        self.last_attendance_time = {}
        self.last_attendance_banner = ""
        self.last_attendance_banner_time = 0.0

        # Unknown Person Tracking & 10s Loitering Hazard State
        self.unknown_person_first_seen = None
        self.unknown_person_last_seen = None
        self.unknown_person_duration = 0.0
        self.is_unknown_hazard_active = False

        # Event cooldown timers
        self.last_event_times = {
            "fire_detected": 0.0,
            "smoke_detected": 0.0,
            "violence_detected": 0.0,
            "unknown_person": 0.0,
        }
        self.last_heartbeat_time = 0.0

    def _load_known_faces(self):
        known = {}
        if not KNOWN_FACES_DIR.exists():
            return known

        for child_folder in KNOWN_FACES_DIR.iterdir():
            if not child_folder.is_dir():
                continue

            features = []
            for img_p in child_folder.glob("*"):
                if img_p.suffix.lower() not in [".jpg", ".jpeg", ".png"]:
                    continue
                im = cv2.imread(str(img_p))
                if im is None:
                    continue
                h, w = im.shape[:2]
                self.face_detector.setInputSize((w, h))
                _, faces = self.face_detector.detect(im)
                if faces is None or len(faces) < 1:
                    continue
                aligned = self.face_recognizer.alignCrop(im, faces[0])
                feat = self.face_recognizer.feature(aligned)
                features.append(feat)

            if features:
                known[child_folder.name] = features
        return known

    def _async_post_attendance(self, child_id: str, confidence: float):
        try:
            resp = requests.post(
                f"{self.api_url}/attendance",
                json={"child_id": child_id, "camera_id": self.camera_id},
                timeout=2.0
            )
            if resp.status_code == 200:
                print(f"\x1b[32m[ATTENDANCE LOGGED]\x1b[0m {child_id} ({confidence*100:.1f}%) saved to PostgreSQL attendance.")
            else:
                print(f"[ATTENDANCE WARN] {resp.status_code}: {resp.text}")
        except Exception as e:
            print(f"[ATTENDANCE ERROR] Failed to dispatch attendance: {e}")

    def _async_post_event(self, payload: dict):
        try:
            resp = requests.post(f"{self.api_url}/events", json=payload, timeout=2.0)
            if resp.status_code == 200:
                data = resp.json()
                print(f"\x1b[32m[EVENT STORED]\x1b[0m {payload['event_type']} ({payload['confidence']}) -> ID #{data.get('event_id')} (Status: {data.get('review_status')})")
                self.backend_online = True
            else:
                print(f"\x1b[31m[EVENT ERROR]\x1b[0m API returned {resp.status_code}: {resp.text}")
                self.backend_online = False
        except Exception as e:
            print(f"\x1b[31m[EVENT DISPATCH FAILED]\x1b[0m Cannot reach backend at {self.api_url}/events: {e}")
            self.backend_online = False

    def _async_post_heartbeat(self):
        try:
            resp = requests.post(
                f"{self.api_url}/camera/heartbeat",
                json={"camera_id": self.camera_id},
                timeout=1.5
            )
            self.backend_online = (resp.status_code == 200)
        except Exception:
            self.backend_online = False

    def trigger_event(self, event_type: str, confidence: float, image_base64: str = None):
        curr_time = time.monotonic()
        if curr_time - self.last_event_times.get(event_type, 0.0) >= EVENT_COOLDOWN_SECONDS:
            now = datetime.now(timezone.utc).isoformat()
            payload = {
                "event_type": event_type,
                "camera_id": self.camera_id,
                "confidence": round(float(confidence), 3),
                "timestamp": now,
                "review_status": "pending_review",
            }
            if image_base64:
                payload["image_base64"] = image_base64
            self.executor.submit(self._async_post_event, payload)
            self.last_event_times[event_type] = curr_time

    def send_heartbeat(self):
        self.executor.submit(self._async_post_heartbeat)

    def compute_motion_energy(self, frame_bgr: np.ndarray) -> float:
        small_gray = cv2.cvtColor(cv2.resize(frame_bgr, (160, 120)), cv2.COLOR_BGR2GRAY)
        if self.prev_gray_frame is None:
            self.prev_gray_frame = small_gray
            return 0.0

        diff = cv2.absdiff(small_gray, self.prev_gray_frame)
        self.prev_gray_frame = small_gray
        return float(np.mean(diff))

    def process_frame(self, frame_bgr: np.ndarray, frame_idx: int):
        # ----------------------------------------------------
        # 1. Fire and Smoke Detection (YOLO)
        # ----------------------------------------------------
        if frame_idx % YOLO_EVERY_N_FRAMES == 0:
            results = self.yolo_model.predict(
                source=frame_bgr,
                conf=YOLO_CONF_THRESHOLD,
                imgsz=YOLO_INFERENCE_SIZE,
                device=0 if self.device.type == "cuda" else "cpu",
                verbose=False,
            )

            new_detections = []
            if len(results) > 0 and results[0].boxes is not None:
                for box in results[0].boxes:
                    cls_id = int(box.cls[0].item())
                    label = self.yolo_model.names.get(cls_id, "unknown")
                    conf = float(box.conf[0].item())
                    coords = box.xyxy[0].cpu().numpy().astype(int)

                    new_detections.append((coords, label, conf))

                    if label == "fire":
                        self.trigger_event("fire_detected", conf)
                    elif label == "smoke":
                        self.trigger_event("smoke_detected", conf)

            self.active_yolo_detections = new_detections

        # ----------------------------------------------------
        # 2. Violence & Abuse Detection (ResNet18 + LSTM)
        # ----------------------------------------------------
        self.motion_level = self.compute_motion_energy(frame_bgr)

        if frame_idx % VIOLENCE_FRAME_STRIDE == 0:
            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            tensor_frame = VIOLENCE_TRANSFORM(frame_rgb)
            self.violence_buffer.append(tensor_frame)

            if len(self.violence_buffer) == VIOLENCE_NUM_FRAMES:
                if self.motion_level < MOTION_DIFF_THRESHOLD:
                    self.raw_prob = 0.05
                else:
                    inp = torch.stack(list(self.violence_buffer)).unsqueeze(0).to(self.device)
                    with torch.no_grad():
                        logits = self.violence_model(inp)
                        probs = torch.softmax(logits, dim=1)
                        self.raw_prob = probs[0, 1].item()

                if self.smoothed_prob == 0.0:
                    self.smoothed_prob = self.raw_prob
                else:
                    self.smoothed_prob = (
                        VIOLENCE_SMOOTHING_ALPHA * self.raw_prob
                        + (1.0 - VIOLENCE_SMOOTHING_ALPHA) * self.smoothed_prob
                    )

                if self.smoothed_prob >= VIOLENCE_PROB_THRESHOLD:
                    self.consecutive_violations += 1
                else:
                    self.consecutive_violations = max(0, self.consecutive_violations - 1)

                if self.consecutive_violations >= VIOLENCE_PERSISTENCE:
                    self.is_violence_active = True
                    self.trigger_event("violence_detected", self.smoothed_prob)
                else:
                    if self.consecutive_violations == 0:
                        self.is_violence_active = False

        # ----------------------------------------------------
        # 3. Face Detection & Child Attendance (YuNet + SFace)
        # ----------------------------------------------------
        curr_t = time.monotonic()
        if curr_t - self.last_face_reload_time >= 15.0:
            self.last_face_reload_time = curr_t
            try:
                self.known_face_features = self._load_known_faces()
            except Exception:
                pass

        if self.face_detector is not None and frame_idx % FACE_EVERY_N_FRAMES == 0:
            h, w = frame_bgr.shape[:2]
            self.face_detector.setInputSize((w, h))
            _, faces = self.face_detector.detect(frame_bgr)
            new_faces = []
            has_unknown_face = False

            if faces is not None:
                for face in faces:
                    x, y, bw, bh = map(int, face[:4])
                    x = max(0, x)
                    y = max(0, y)
                    bw = min(bw, w - x)
                    bh = min(bh, h - y)

                    best_id = "UNKNOWN"
                    best_score = -1.0

                    if self.face_recognizer is not None and self.known_face_features:
                        try:
                            aligned = self.face_recognizer.alignCrop(frame_bgr, face)
                            feat = self.face_recognizer.feature(aligned)

                            for cid, ref_feats in self.known_face_features.items():
                                for ref in ref_feats:
                                    sc = self.face_recognizer.match(
                                        feat, ref, cv2.FaceRecognizerSF_FR_COSINE
                                    )
                                    if sc > best_score:
                                        best_score = sc
                                        best_id = cid
                        except Exception:
                            pass

                    is_known = (best_score >= FACE_SIMILARITY_THRESHOLD and best_id != "UNKNOWN")
                    flabel = best_id if is_known else "UNKNOWN"
                    fconf = max(0.0, best_score)
                    new_faces.append(((x, y, bw, bh), flabel, fconf, is_known))

                    # Attendance action for enrolled children
                    if is_known:
                        curr_t = time.monotonic()
                        if curr_t - self.last_attendance_time.get(best_id, 0.0) >= ATTENDANCE_COOLDOWN_SECONDS:
                            self.last_attendance_time[best_id] = curr_t
                            self.attendance_logged_today.add(best_id)
                            self.last_attendance_banner = f"CHECK-IN: {best_id.upper()}"
                            self.last_attendance_banner_time = curr_t
                            self.executor.submit(self._async_post_attendance, best_id, fconf)
                    else:
                        has_unknown_face = True

            # ------------------------------------------------------------------
            # Unknown Person Presence Timer & >10s Hazard Trigger
            # ------------------------------------------------------------------
            now_t = time.monotonic()
            if has_unknown_face:
                if self.unknown_person_first_seen is None:
                    self.unknown_person_first_seen = now_t
                self.unknown_person_last_seen = now_t
                self.unknown_person_duration = now_t - self.unknown_person_first_seen

                # Trigger Hazard only when unknown person is present for > 10.0 seconds
                if self.unknown_person_duration >= UNKNOWN_PERSON_HAZARD_THRESHOLD:
                    self.is_unknown_hazard_active = True
                    if now_t - self.last_event_times.get("unknown_person", 0.0) >= UNKNOWN_PERSON_COOLDOWN_SECONDS:
                        self.last_event_times["unknown_person"] = now_t

                        # Capture snapshot photo with bounding box evidence
                        snap_frame = frame_bgr.copy()
                        for (ubox, _, _, is_k) in new_faces:
                            if not is_k:
                                ux, uy, ubw, ubh = ubox
                                cv2.rectangle(snap_frame, (ux, uy), (ux + ubw, uy + ubh), (0, 0, 230), 2)
                                cv2.rectangle(snap_frame, (ux, max(0, uy - 22)), (ux + 175, uy), (0, 0, 230), -1)
                                cv2.putText(snap_frame, "UNKNOWN PERSON (>10s)", (ux + 4, max(14, uy - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)

                        ret_enc, enc_buf = cv2.imencode(".jpg", snap_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                        img_b64 = None
                        if ret_enc:
                            img_b64 = "data:image/jpeg;base64," + base64.b64encode(enc_buf).decode("utf-8")

                        self.trigger_event("unknown_person", 0.95, image_base64=img_b64)
                        print(f"\x1b[31m[HAZARD ALERT]\x1b[0m Captured unknown person photo ({self.unknown_person_duration:.1f}s loitering) -> Dispatched to review!")
                else:
                    self.is_unknown_hazard_active = False
            else:
                # Reset if no unknown face seen for > 2.5s (tolerates momentary head turns/occlusions)
                if self.unknown_person_last_seen is not None and (now_t - self.unknown_person_last_seen > 2.5):
                    self.unknown_person_first_seen = None
                    self.unknown_person_last_seen = None
                    self.unknown_person_duration = 0.0
                    self.is_unknown_hazard_active = False

            self.active_face_detections = new_faces
        elif self.unknown_person_first_seen is not None:
            # Keep timer running smoothly across interleaved frame intervals
            self.unknown_person_duration = time.monotonic() - self.unknown_person_first_seen

    def draw_overlay(self, frame_bgr: np.ndarray, fps: float) -> np.ndarray:
        out = frame_bgr.copy()
        h, w = out.shape[:2]

        # 1. Draw YOLO Bounding Boxes (Fire / Smoke)
        for (x1, y1, x2, y2), label, conf in self.active_yolo_detections:
            color = (0, 69, 255) if label == "fire" else (180, 180, 180)
            cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
            tag = f"{label.upper()} {int(conf * 100)}%"
            cv2.putText(out, tag, (x1, max(18, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2, cv2.LINE_AA)

        # 2. Draw Facial Bounding Boxes & Attendance Status
        for (fx, fy, fbw, fbh), flabel, fconf, is_known in self.active_face_detections:
            if is_known:
                fcolor = (0, 220, 80)
                tag = f"{flabel.upper()} [PRESENT]"
            else:
                if self.is_unknown_hazard_active:
                    fcolor = (0, 0, 230)  # Urgent Red Hazard
                    tag = f"HAZARD: UNKNOWN PERSON ({int(self.unknown_person_duration)}s)"
                else:
                    fcolor = (0, 140, 255)  # Orange Warning with timer countdown
                    secs = int(self.unknown_person_duration)
                    tag = f"UNKNOWN ({secs}s/10s)"

            tag_w = len(tag) * 9 + 8
            cv2.rectangle(out, (fx, fy), (fx + fbw, fy + fbh), fcolor, 2)
            cv2.rectangle(out, (fx, max(0, fy - 20)), (fx + tag_w, fy), fcolor, -1)
            cv2.putText(out, tag, (fx + 4, max(14, fy - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1, cv2.LINE_AA)

        # 2. Top Banner Status
        has_fire = any(l == "fire" for _, l, _ in self.active_yolo_detections)
        has_smoke = any(l == "smoke" for _, l, _ in self.active_yolo_detections)

        if has_fire:
            status_text = "CRITICAL ALERT: FIRE DETECTED!"
            status_color = (0, 0, 230)
        elif self.is_violence_active:
            status_text = "ALERT: VIOLENCE / PHYSICAL FIGHT"
            status_color = (0, 60, 230)
        elif has_smoke:
            status_text = "WARNING: SMOKE DETECTED"
            status_color = (0, 140, 255)
        elif self.is_unknown_hazard_active:
            status_text = f"SECURITY ALERT: UNKNOWN PERSON ({int(self.unknown_person_duration)}s > 10s)"
            status_color = (0, 69, 255)
        elif self.is_fallback_mode:
            status_text = "DEMO FEED: ENVIRONMENT SAFE (Webcam Offline)"
            status_color = (180, 120, 20)
        else:
            status_text = "STATUS: SAFE / NORMAL ACTIVITY"
            status_color = (40, 180, 40)

        overlay = out.copy()
        cv2.rectangle(overlay, (0, 0), (w, 52), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.75, out, 0.25, 0, out)

        # 1. Right-aligned FPS meter
        fps_text = f"FPS: {fps:.1f}"
        (fw, _), _ = cv2.getTextSize(fps_text, cv2.FONT_HERSHEY_SIMPLEX, 0.52, 2)
        fps_x = w - fw - 16
        cv2.putText(out, fps_text, (fps_x, 33), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 255, 255), 2, cv2.LINE_AA)

        # 2. Status text with dynamic auto-scaling to guarantee zero overlap with FPS
        cv2.circle(out, (22, 26), 10, status_color, -1)
        avail_w = max(100, fps_x - 52)
        font_scale = 0.60
        (tw, _), _ = cv2.getTextSize(status_text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 2)
        if tw > avail_w:
            font_scale = max(0.38, font_scale * (avail_w / tw))

        cv2.putText(out, status_text, (42, 33), cv2.FONT_HERSHEY_SIMPLEX, font_scale, (255, 255, 255), 2, cv2.LINE_AA)

        # Check-in confirmation banner ribbon
        if self.last_attendance_banner and (time.monotonic() - self.last_attendance_banner_time < 3.5):
            ribbon = out.copy()
            cv2.rectangle(ribbon, (0, 52), (w, 88), (0, 150, 45), -1)
            cv2.addWeighted(ribbon, 0.85, out, 0.15, 0, out)
            cv2.putText(out, f"{self.last_attendance_banner}", (20, 78), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2, cv2.LINE_AA)

        # 3. Bottom Banner for Real-Time Metrics
        cv2.rectangle(overlay, (0, h - 52), (w, h), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.75, out, 0.25, 0, out)

        prob_pct = int(self.smoothed_prob * 100)
        motion_status = "Active" if self.motion_level >= MOTION_DIFF_THRESHOLD else "Still"
        backend_status = "Online" if self.backend_online is True else ("Offline" if self.backend_online is False else "Connecting")
        src_tag = "Demo Loop" if self.is_fallback_mode else "Live Camera"

        metrics_label = (
            f"Src: {src_tag} | "
            f"Abuse: {prob_pct}% | "
            f"Faces: {len(self.active_face_detections)} | "
            f"Checked-in: {len(self.attendance_logged_today)} | API: {backend_status}"
        )

        # Abuse Progress Bar
        bar_x = w - 190
        bar_y = h - 34
        bar_w = 175
        bar_h = 14
        cv2.rectangle(out, (bar_x, bar_y), (bar_x + bar_w, bar_y + bar_h), (80, 80, 80), 1)
        fill_w = int(bar_w * min(1.0, self.smoothed_prob))
        bar_color = (0, 0, 220) if self.is_violence_active else (40, 180, 40)
        cv2.rectangle(out, (bar_x, bar_y), (bar_x + fill_w, bar_y + bar_h), bar_color, -1)
        thresh_x = int(bar_x + bar_w * VIOLENCE_PROB_THRESHOLD)
        cv2.line(out, (thresh_x, bar_y - 2), (thresh_x, bar_y + bar_h + 2), (0, 255, 255), 2)

        # Auto-scale metrics label to avoid colliding with progress bar
        avail_bar_w = max(100, bar_x - 25)
        m_scale = 0.48
        (mw, _), _ = cv2.getTextSize(metrics_label, cv2.FONT_HERSHEY_SIMPLEX, m_scale, 1)
        if mw > avail_bar_w:
            m_scale = max(0.35, m_scale * (avail_bar_w / mw))
        cv2.putText(out, metrics_label, (15, h - 20), cv2.FONT_HERSHEY_SIMPLEX, m_scale, (240, 240, 240), 1, cv2.LINE_AA)

        return out

    def open_camera_source(self, source="0"):
        """
        Intelligently opens the video source:
        1. If source is a video file or stream URL (non-numeric), opens directly.
        2. If source is numeric (index 0, 1, 2, ...):
           Tries requested index, followed by alternative indices (0, 1, 2, 3) across backends:
           DirectShow (CAP_DSHOW), Media Foundation (CAP_MSMF), and Default.
           Validates that test read actually returns a valid frame.
        3. If no physical webcam is accessible (e.g. privacy shutter closed or permissions blocked):
           Seamlessly falls back to a safety dataset video loop to keep the stream live,
           and logs clear diagnostic instructions for the user.
        """
        is_numeric = str(source).strip().isdigit()
        if not is_numeric:
            print(f"[CAMERA] Opening custom video/stream path: {source}")
            cap = cv2.VideoCapture(str(source))
            if cap.isOpened():
                return cap, False, False, str(source)
            return None, False, False, str(source)

        target_idx = int(source)
        # Order to probe: requested index first, then others
        indices_to_try = [target_idx] + [i for i in [0, 1, 2, 3] if i != target_idx]
        backends_to_try = [
            (cv2.CAP_DSHOW, "DirectShow"),
            (cv2.CAP_MSMF, "Media Foundation"),
            (None, "Default"),
        ]

        print(f"[CAMERA] Scanning camera devices across indices {indices_to_try}...")
        for idx in indices_to_try:
            for backend, b_name in backends_to_try:
                try:
                    cap = cv2.VideoCapture(idx, backend) if backend is not None else cv2.VideoCapture(idx)
                    if cap.isOpened():
                        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                        ret, test_frame = cap.read()
                        if ret and test_frame is not None and test_frame.size > 0:
                            cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
                            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
                            cap.set(cv2.CAP_PROP_FPS, CAMERA_FPS)
                            print(f"\x1b[32m[CAMERA OK]\x1b[0m Connected to Live Webcam {idx} via {b_name} ({test_frame.shape[1]}x{test_frame.shape[0]})")
                            return cap, True, False, f"Live Webcam (Device {idx}, {b_name})"
                        cap.release()
                except Exception:
                    pass

        # No physical webcam could be accessed
        print("\n" + "=" * 70)
        print("\x1b[33m[CAMERA NOTICE] Physical webcam was not accessible on indices 0, 1, or 2.\x1b[0m")
        print("To enable your physical camera in Windows:")
        print("  1. Check your laptop's physical webcam slider / Fn key shutter.")
        print("  2. Open Windows Settings -> Privacy & Security -> Camera:")
        print("     Ensure 'Camera access' and 'Let desktop apps access your camera' are ON.")
        print("  3. Ensure no other application (Zoom, Teams, Camera App) is holding the webcam.")
        print("\x1b[36m[CAMERA FAILSAFE]\x1b[0m Running demo safety simulation stream so live video feed is active.")
        print("=" * 70 + "\n")

        # Locate sample dataset video for fallback loop
        candidate_paths = [
            BASE_DIR.parent / "datasets" / "RWF-2000" / "train" / "Train_Fight" / "-1l5631l3fg_0.avi",
            BASE_DIR.parent / "datasets" / "RWF-2000" / "val" / "Val_Fight" / "0Ow4cotKOuw_0.avi",
            BASE_DIR.parent / "datasets" / "RWF-2000" / "train" / "Train_Fight" / "0H2s9UJcNJ0_0.avi",
        ]
        for p in candidate_paths:
            if p.exists():
                cap = cv2.VideoCapture(str(p))
                if cap.isOpened():
                    print(f"[CAMERA] Fallback demo video loaded: {p.name}")
                    return cap, False, True, f"Demo Video ({p.name})"

        # Fallback to any avi file found in datasets/
        for p in (BASE_DIR.parent / "datasets").glob("**/*.avi"):
            cap = cv2.VideoCapture(str(p))
            if cap.isOpened():
                print(f"[CAMERA] Fallback demo video loaded: {p.name}")
                return cap, False, True, f"Demo Video ({p.name})"

        print("\x1b[36m[CAMERA SIMULATOR]\x1b[0m Starting synthetic safety standby stream.")
        return SyntheticCamera(), False, True, "Simulated Standby Camera Feed"

    def run(self, source="0"):
        global latest_jpeg_bytes, DEFAULT_CAMERA_ID

        # Start background stream server
        print(f"[STREAM] Starting unified stream on http://{STREAM_HOST}:{STREAM_PORT} ...")
        server_thread = threading.Thread(target=start_stream_server, daemon=True, name="StreamServer")
        server_thread.start()

        cap, is_live_webcam, is_fallback, source_desc = self.open_camera_source(source)
        self.is_fallback_mode = is_fallback
        self.source_desc = source_desc

        if cap is None:
            print("\x1b[31m[ERROR]\x1b[0m Neither webcam nor fallback video could be loaded.")
            return

        print(f"[OK] Video feed active: {source_desc}")
        print(f"👉 Live Web Dashboard: http://localhost:5173 (Stream Port {STREAM_PORT})")

        frame_idx = 0
        fps_start = time.monotonic()
        fps_frames = 0
        fps = 30.0

        try:
            while True:
                # -------------------------------------------------------
                # Check for a pending camera switch request
                # -------------------------------------------------------
                with _switch_lock:
                    switch_cam_id = _pending_camera_switch.get("camera_id")
                    switch_dev_idx = _pending_camera_switch.get("device_index")

                if switch_cam_id is not None:
                    print(f"\x1b[36m[CAMERA SWITCH]\x1b[0m Switching to {switch_cam_id} (device {switch_dev_idx})...")
                    new_cap, new_live, new_fallback, new_desc = self.open_camera_source(str(switch_dev_idx))
                    if new_cap is not None:
                        cap.release()
                        cap = new_cap
                        is_live_webcam = new_live
                        is_fallback = new_fallback
                        source_desc = new_desc
                        self.is_fallback_mode = is_fallback
                        self.source_desc = source_desc
                        self.camera_id = switch_cam_id
                        DEFAULT_CAMERA_ID = switch_cam_id
                        # Reset violence/state buffers on camera switch
                        self.violence_buffer.clear()
                        self.prev_gray_frame = None
                        self.smoothed_prob = 0.0
                        self.raw_prob = 0.0
                        self.consecutive_violations = 0
                        self.is_violence_active = False
                        frame_idx = 0
                        print(f"\x1b[32m[CAMERA SWITCH OK]\x1b[0m Now streaming: {new_desc}")
                    else:
                        print(f"\x1b[31m[CAMERA SWITCH FAIL]\x1b[0m Could not open device {switch_dev_idx}. Keeping current feed.")
                    with _switch_lock:
                        _pending_camera_switch["camera_id"] = None
                        _pending_camera_switch["device_index"] = None

                ret, frame = cap.read()
                if not ret or frame is None:
                    if is_fallback or not is_live_webcam:
                        # Seamlessly loop fallback video
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        time.sleep(0.01)
                        continue
                    else:
                        print("[WARN] Camera frame read dropped. Retrying...")
                        time.sleep(0.05)
                        continue

                # Throttle demo video loop to match natural ~30 FPS camera speed
                if is_fallback or not is_live_webcam:
                    time.sleep(0.033)

                frame_idx += 1
                fps_frames += 1
                curr_time = time.monotonic()

                if curr_time - fps_start >= 1.0:
                    fps = fps_frames / (curr_time - fps_start)
                    fps_frames = 0
                    fps_start = curr_time

                # Heartbeat check
                if curr_time - self.last_heartbeat_time >= HEARTBEAT_INTERVAL_SECONDS:
                    self.send_heartbeat()
                    self.last_heartbeat_time = curr_time

                # Process all detections
                self.process_frame(frame, frame_idx)
                annotated = self.draw_overlay(frame, fps)

                # Push to web stream buffer
                encoded, jpeg = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY])
                if encoded:
                    with frame_lock:
                        latest_jpeg_bytes = jpeg.tobytes()

                # Desktop preview
                if not self.headless:
                    cv2.imshow("Saraathi - Unified Safety Camera (Fire, Smoke & Abuse Detection)", annotated)
                    if (cv2.waitKey(1) & 0xFF) == ord("q"):
                        break

        finally:
            cap.release()
            if not self.headless:
                cv2.destroyAllWindows()
            self.executor.shutdown(wait=False)
            print("[INFO] Camera released.")


def main():
    parser = argparse.ArgumentParser(description="Saraathi Unified Multi-Modal Safety Engine")
    parser.add_argument("--source", default="0", help="Camera source (0 for webcam or path to video)")
    parser.add_argument("--checkpoint", default=str(DEFAULT_VIOLENCE_CHECKPOINT), help="Violence checkpoint path")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="FastAPI backend URL")
    parser.add_argument("--camera-id", default=DEFAULT_CAMERA_ID, help="Camera identifier")
    parser.add_argument("--headless", action="store_true", help="Run in background without desktop window")
    args = parser.parse_args()

    detector = UnifiedSafetyDetector(
        violence_checkpoint=Path(args.checkpoint),
        api_url=args.api_url,
        camera_id=args.camera_id,
        headless=args.headless,
    )
    detector.run(args.source)


if __name__ == "__main__":
    main()
