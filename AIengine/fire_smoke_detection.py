
import time
import threading
from datetime import datetime, timezone
from pathlib import Path

import cv2
import requests
import torch
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from huggingface_hub import hf_hub_download
from ultralytics import YOLO


# ==================================================
# CONFIGURATION
# ==================================================

API_URL = "http://127.0.0.1:8000/events"
CAMERA_ID = "camera_01"

CONFIDENCE_THRESHOLD = 0.60
ALERT_COOLDOWN_SECONDS = 15
API_TIMEOUT_SECONDS = 3

STREAM_HOST = "127.0.0.1"
STREAM_PORT = 8001

FRAME_RETRY_SECONDS = 1
JPEG_QUALITY = 70

CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
CAMERA_FPS = 15

INFERENCE_SIZE = 320
INFERENCE_EVERY_N_FRAMES = 3

# Reduce CPU thread contention.
torch.set_num_threads(2)
cv2.setNumThreads(1)

BASE_DIR = Path(__file__).resolve().parent
MODEL_DIR = BASE_DIR / "models"
MODEL_DIR.mkdir(parents=True, exist_ok=True)


# ==================================================
# LIVE VIDEO STREAM SERVER
# ==================================================

stream_app = FastAPI(title="Saraathi Camera Stream")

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

latest_jpeg = None
frame_lock = threading.Lock()


def generate_frames():
    """Send the latest annotated webcam frame as MJPEG."""
    while True:
        with frame_lock:
            frame_bytes = latest_jpeg

        if frame_bytes is None:
            time.sleep(0.1)
            continue

        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            b"Cache-Control: no-cache\r\n\r\n"
            + frame_bytes
            + b"\r\n"
        )

        time.sleep(0.03)


@stream_app.get("/")
def stream_home():
    return {
        "service": "Saraathi live camera stream",
        "video_url": "/video_feed",
        "health_url": "/stream_health",
    }


@stream_app.get("/video_feed")
def video_feed():
    return StreamingResponse(
        generate_frames(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache"},
    )


@stream_app.get("/stream_health")
def stream_health():
    with frame_lock:
        ready = latest_jpeg is not None

    return {
        "service": "Saraathi live camera",
        "stream_ready": ready,
        "camera_id": CAMERA_ID,
    }


# ==================================================
# START STREAM SERVER
# ==================================================

def run_stream_server():
    uvicorn.run(
        stream_app,
        host=STREAM_HOST,
        port=STREAM_PORT,
        log_level="warning",
    )


# ==================================================
# FIRE AND SMOKE DETECTION
# ==================================================

def main():
    global latest_jpeg

    camera = None

    print("=" * 55)
    print("SARAATHI FIRE AND SMOKE DETECTION")
    print("=" * 55)
    print("[INFO] Optimized CPU mode")
    print(f"[INFO] Inference size: {INFERENCE_SIZE}")
    print(
        "[INFO] Inference frequency: "
        f"every {INFERENCE_EVERY_N_FRAMES} frames"
    )

    try:
        # ----------------------------------------------
        # LOAD MODEL
        # ----------------------------------------------

        print("[1/4] Loading YOLO model...")

        weights_path = hf_hub_download(
            repo_id="rabahdev/fire-smoke-yolov8n",
            filename="best.pt",
        )

        model = YOLO(weights_path)

        print("[OK] Model loaded.")
        print("Classes:", model.names)
        print("Confidence threshold:", CONFIDENCE_THRESHOLD)

        # ----------------------------------------------
        # START LIVE STREAM SERVER
        # ----------------------------------------------

        print("[2/4] Starting live-stream server...")

        stream_thread = threading.Thread(
            target=run_stream_server,
            daemon=True,
        )
        stream_thread.start()

        time.sleep(1)

        # ----------------------------------------------
        # OPEN WEBCAM
        # ----------------------------------------------

        print("[3/4] Opening webcam...")

        camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)

        if not camera.isOpened():
            print("[WARNING] DirectShow failed. Trying default backend.")
            camera.release()
            camera = cv2.VideoCapture(0)

        if not camera.isOpened():
            print("[ERROR] Cannot open webcam.")
            print("Check Windows camera permissions.")
            print("Close other applications using the webcam.")
            return

        camera.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
        camera.set(cv2.CAP_PROP_FPS, CAMERA_FPS)
        camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        print("[OK] Webcam opened.")

        # ----------------------------------------------
        # INITIALIZE DETECTION STATE
        # ----------------------------------------------

        last_alert_time = {
            "fire_detected": 0.0,
            "smoke_detected": 0.0,
        }

        consecutive_frame_failures = 0
        frame_count = 0

        print("[4/4] Detection engine started.")
        print("Video: http://127.0.0.1:8001/video_feed")
        print("Health: http://127.0.0.1:8001/stream_health")
        print("Press Q in the OpenCV window to stop.")
        print("")

        # ----------------------------------------------
        # MAIN CAMERA LOOP
        # ----------------------------------------------

        while True:
            success, frame = camera.read()

            if not success or frame is None:
                consecutive_frame_failures += 1

                print(
                    "[CAMERA WARNING] Frame read failed. "
                    f"Attempt {consecutive_frame_failures}/10"
                )

                if consecutive_frame_failures >= 10:
                    print("[ERROR] Ten consecutive camera reads failed.")
                    break

                time.sleep(FRAME_RETRY_SECONDS)
                continue

            consecutive_frame_failures = 0
            frame_count += 1

            # Run YOLO only once every N frames.
            if frame_count % INFERENCE_EVERY_N_FRAMES == 0:

                results = model.predict(
                    source=frame,
                    conf=CONFIDENCE_THRESHOLD,
                    imgsz=INFERENCE_SIZE,
                    device="cpu",
                    max_det=10,
                    verbose=False,
                )

                now = time.monotonic()

                # --------------------------------------
                # PROCESS DETECTIONS
                # --------------------------------------

                for result in results:
                    for box in result.boxes:

                        class_id = int(box.cls[0].item())
                        confidence = float(box.conf[0].item())

                        class_name = str(
                            model.names[class_id]
                        ).strip().lower()

                        if "fire" in class_name:
                            event_type = "fire_detected"
                            display_name = "FIRE"

                        elif "smoke" in class_name:
                            event_type = "smoke_detected"
                            display_name = "SMOKE"

                        else:
                            continue

                        x1, y1, x2, y2 = map(
                            int,
                            box.xyxy[0].tolist(),
                        )

                        # Draw bounding box.
                        cv2.rectangle(
                            frame,
                            (x1, y1),
                            (x2, y2),
                            (0, 0, 255),
                            2,
                        )

                        # Draw label and confidence.
                        cv2.putText(
                            frame,
                            f"{display_name}: {confidence:.2f}",
                            (x1, max(25, y1 - 10)),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.7,
                            (0, 0, 255),
                            2,
                        )

                        # ----------------------------------
                        # SAVE EVENT WITH COOLDOWN
                        # ----------------------------------

                        if (
                            now - last_alert_time[event_type]
                            >= ALERT_COOLDOWN_SECONDS
                        ):
                            payload = {
                                "event_type": event_type,
                                "camera_id": CAMERA_ID,
                                "confidence": confidence,
                                "timestamp": datetime.now(
                                    timezone.utc
                                ).isoformat(),
                                "review_status": "pending_review",
                            }

                            print(
                                f"[{display_name} DETECTED] "
                                f"Confidence: {confidence:.2f}"
                            )

                            try:
                                response = requests.post(
                                    API_URL,
                                    json=payload,
                                    timeout=API_TIMEOUT_SECONDS,
                                )
                                response.raise_for_status()

                                data = response.json()

                                print(
                                    "[EVENT SAVED] Event ID:",
                                    data.get("event_id"),
                                )

                                # Start cooldown only after saving.
                                last_alert_time[event_type] = now

                            except requests.RequestException as error:
                                print("[API ERROR]", error)

            # ----------------------------------------------
            # ENCODE FRAME FOR WEB STREAM
            # ----------------------------------------------

            encoded, buffer = cv2.imencode(
                ".jpg",
                frame,
                [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY],
            )

            if encoded:
                with frame_lock:
                    latest_jpeg = buffer.tobytes()

            # ----------------------------------------------
            # DISPLAY LOCAL CAMERA WINDOW
            # ----------------------------------------------

            cv2.imshow(
                "Saraathi - Fire and Smoke Detection",
                frame,
            )

            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                print("[STOP] Q key pressed.")
                break

    except KeyboardInterrupt:
        print("[STOP] Ctrl+C received.")

    except Exception as error:
        print("[FATAL ERROR]", repr(error))
        raise

    finally:
        print("[DEBUG] Cleanup started.")

        if camera is not None:
            camera.release()

        cv2.destroyAllWindows()

        with frame_lock:
            latest_jpeg = None

        print("[DEBUG] Webcam released.")
        print("Fire and smoke detection stopped.")


if __name__ == "__main__":
    main()
