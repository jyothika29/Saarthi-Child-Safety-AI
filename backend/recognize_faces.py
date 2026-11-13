import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import requests

# ==================================================
# 1. CONFIGURATION
# ==================================================
BASE_DIR = Path(__file__).resolve().parent
MODEL_DIR = BASE_DIR / "models"
FACES_DIR = BASE_DIR / "known_faces"

YUNET = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
SFACE = MODEL_DIR / "face_recognition_sface_2021dec.onnx"

API_BASE_URL = "http://127.0.0.1:8000"
ATTENDANCE_URL = f"{API_BASE_URL}/attendance"
EVENTS_URL = f"{API_BASE_URL}/events"

CAMERA_ID = "camera_01"

SIMILARITY_THRESHOLD = 0.363  # OpenCV Zoo recommended cosine similarity threshold
ATTENDANCE_COOLDOWN_SECONDS = 30  # Don't re-log attendance for same child within 30s
UNKNOWN_ALERT_COOLDOWN = 15
API_TIMEOUT = 3.0

# ==================================================
# 2. CHECK REQUIRED FILES
# ==================================================
if not YUNET.exists():
    raise FileNotFoundError(f"YuNet model not found: {YUNET}")

if not SFACE.exists():
    raise FileNotFoundError(f"SFace model not found: {SFACE}")

if not FACES_DIR.exists():
    FACES_DIR.mkdir(parents=True, exist_ok=True)

# ==================================================
# 3. INITIALIZE FACE MODELS
# ==================================================
detector = cv2.FaceDetectorYN.create(
    str(YUNET), "", (320, 320), 0.60, 0.3, 5000
)
recognizer = cv2.FaceRecognizerSF.create(str(SFACE), "")

# ==================================================
# 4. LOAD REGISTERED CHILD FACE FEATURES
# ==================================================
def load_known_faces():
    known = {}
    if not FACES_DIR.exists():
        return known

    for child_folder in FACES_DIR.iterdir():
        if not child_folder.is_dir():
            continue

        features = []
        for image_path in child_folder.glob("*"):
            if image_path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                continue

            image = cv2.imread(str(image_path))
            if image is None:
                continue

            h, w = image.shape[:2]
            detector.setInputSize((w, h))
            _, faces = detector.detect(image)

            if faces is None or len(faces) < 1:
                continue

            aligned = recognizer.alignCrop(image, faces[0])
            feat = recognizer.feature(aligned)
            features.append(feat)

        if features:
            known[child_folder.name] = features
            print(f"[REGISTERED] {child_folder.name}: {len(features)} reference photos loaded")

    return known

known_faces = load_known_faces()
print(f"Total enrolled children: {len(known_faces)} -> {list(known_faces.keys())}")

# ==================================================
# 5. ATTENDANCE & EVENT DISPATCHING
# ==================================================
attendance_logged_today = set()
last_attendance_time = {}
last_unknown_event_time = 0.0

def submit_attendance(child_id: str, confidence: float):
    if child_id == "UNKNOWN":
        return

    now = time.monotonic()
    last_time = last_attendance_time.get(child_id, 0.0)
    if now - last_time < ATTENDANCE_COOLDOWN_SECONDS:
        return

    last_attendance_time[child_id] = now

    try:
        resp = requests.post(
            ATTENDANCE_URL,
            json={
                "child_id": child_id,
                "camera_id": CAMERA_ID,
            },
            timeout=API_TIMEOUT,
        )
        if resp.status_code == 200:
            data = resp.json()
            attendance_logged_today.add(child_id)
            print(f"\x1b[32m[ATTENDANCE LOGGED]\x1b[0m {child_id} (conf: {confidence:.2f}) -> {data.get('message')}")
        else:
            print(f"[ATTENDANCE API] Response {resp.status_code}: {resp.text}")
    except Exception as exc:
        print(f"[ATTENDANCE ERROR] Could not submit attendance: {exc}")

def report_unknown_person(score: float):
    global last_unknown_event_time
    now = time.monotonic()
    if now - last_unknown_event_time < UNKNOWN_ALERT_COOLDOWN:
        return

    last_unknown_event_time = now
    conf = max(0.5, min(0.95, round(1.0 - max(0.0, score), 2)))

    print(f"\x1b[33m[SECURITY ALERT]\x1b[0m Unrecognized Person Detected! Similarity: {score:.2f}")
    try:
        requests.post(
            EVENTS_URL,
            json={
                "event_type": "unknown_person",
                "camera_id": CAMERA_ID,
                "confidence": conf,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "review_status": "pending_review",
            },
            timeout=API_TIMEOUT,
        )
    except Exception as exc:
        print(f"[EVENT ERROR] Could not log unknown person: {exc}")

# ==================================================
# 6. WEBCAM INITIALIZATION & MAIN RECOGNITION LOOP
# ==================================================
def main():
    parser = argparse.ArgumentParser(description="Saraathi Face Detection & Child Attendance")
    parser.add_argument("--source", default=None, help="Camera index or video file")
    args = parser.parse_args()

    camera = None
    sources_to_try = [int(args.source)] if args.source is not None else [0, 1]

    for src in sources_to_try:
        cap = cv2.VideoCapture(src, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(src)
        if cap.isOpened():
            ret, test_f = cap.read()
            if ret and test_f is not None:
                camera = cap
                print(f"\x1b[32m[CAMERA OK]\x1b[0m Connected to video source {src}")
                break
            cap.release()

    if camera is None or not camera.isOpened():
        print("\x1b[31m[ERROR]\x1b[0m Could not connect to any camera.")
        sys.exit(1)

    print("\n=======================================================")
    print("  SARAATHI FACE DETECTION & CHILD ATTENDANCE ENGINE")
    print("=======================================================")
    print(" • Automatic YuNet Face Detection")
    print(" • Deep SFace Embedding Comparison (Cosine >= 0.363)")
    print(" • Instant Check-in to PostgreSQL (/attendance)")
    print(" • Press 'q' to stop.")
    print("=======================================================\n")

    try:
        while True:
            ok, frame = camera.read()
            if not ok or frame is None:
                break

            h, w = frame.shape[:2]
            detector.setInputSize((w, h))
            _, faces = detector.detect(frame)

            face_count = 0
            if faces is not None:
                face_count = len(faces)
                for face in faces:
                    aligned = recognizer.alignCrop(frame, face)
                    feature = recognizer.feature(aligned)

                    best_id = "UNKNOWN"
                    best_score = -1.0

                    # Compare against all enrolled children
                    for child_id, ref_features in known_faces.items():
                        for ref in ref_features:
                            score = recognizer.match(
                                feature, ref, cv2.FaceRecognizerSF_FR_COSINE
                            )
                            if score > best_score:
                                best_score = score
                                best_id = child_id

                    # Decide identity
                    is_recognized = (best_score >= SIMILARITY_THRESHOLD and best_id != "UNKNOWN")
                    x, y, bw, bh = map(int, face[:4])
                    x = max(0, x)
                    y = max(0, y)
                    bw = min(bw, w - x)
                    bh = min(bh, h - y)

                    if is_recognized:
                        color = (0, 255, 0)
                        label = f"{best_id} [PRESENT]"
                        submit_attendance(best_id, best_score)
                    else:
                        color = (0, 140, 255)
                        label = "UNKNOWN"
                        report_unknown_person(best_score)

                    # Bounding Box
                    cv2.rectangle(frame, (x, y), (x + bw, y + bh), color, 2)
                    # Label Banner
                    cv2.rectangle(frame, (x, max(0, y - 26)), (x + len(label) * 11, y), color, -1)
                    cv2.putText(
                        frame,
                        label,
                        (x + 4, max(18, y - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.52,
                        (0, 0, 0),
                        2,
                        cv2.LINE_AA,
                    )

            # HUD Telemetry
            cv2.putText(
                frame,
                f"Faces: {face_count} | Attended: {len(attendance_logged_today)}",
                (14, 28),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 255, 255),
                2,
                cv2.LINE_AA,
            )

            cv2.imshow("Saraathi - Face Detection Attendance", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

    finally:
        camera.release()
        cv2.destroyAllWindows()
        print("Saraathi face detection stopped.")

if __name__ == "__main__":
    main()
