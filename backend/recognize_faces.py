
import cv2
import requests
import time
from datetime import datetime, timezone
from pathlib import Path

# ==================================================
# 1. CONFIGURATION
# ==================================================

BASE_DIR = Path(__file__).parent
MODEL_DIR = BASE_DIR / "models"
FACES_DIR = BASE_DIR / "known_faces"

YUNET = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
SFACE = MODEL_DIR / "face_recognition_sface_2021dec.onnx"

API_BASE_URL = "http://127.0.0.1:8000"
ATTENDANCE_URL = f"{API_BASE_URL}/attendance"
EVENTS_URL = f"{API_BASE_URL}/events"

CAMERA_ID = "camera_01"

SIMILARITY_THRESHOLD = 0.363
RETRY_SECONDS = 10
UNKNOWN_ALERT_COOLDOWN = 10
API_TIMEOUT = 3

# ==================================================
# 2. CHECK REQUIRED FILES
# ==================================================

if not YUNET.exists():
    raise FileNotFoundError(f"YuNet model not found: {YUNET}")

if not SFACE.exists():
    raise FileNotFoundError(f"SFace model not found: {SFACE}")

if not FACES_DIR.exists():
    raise FileNotFoundError(f"Known faces folder not found: {FACES_DIR}")

# ==================================================
# 3. INITIALIZE FACE MODELS
# ==================================================

detector = cv2.FaceDetectorYN.create(
    str(YUNET), "", (320, 320), 0.85, 0.3, 5000
)

recognizer = cv2.FaceRecognizerSF.create(str(SFACE), "")

# ==================================================
# 4. LOAD REGISTERED FACE FEATURES
# ==================================================

known_faces = {}

for child_folder in FACES_DIR.iterdir():
    if not child_folder.is_dir():
        continue

    features = []

    for image_path in child_folder.glob("*"):
        if image_path.suffix.lower() not in {
            ".jpg", ".jpeg", ".png"
        }:
            continue

        image = cv2.imread(str(image_path))

        if image is None:
            print(f"[WARNING] Cannot read image: {image_path.name}")
            continue

        h, w = image.shape[:2]
        detector.setInputSize((w, h))
        _, faces = detector.detect(image)

        if faces is None or len(faces) != 1:
            print(f"[WARNING] Skipping image: {image_path.name}")
            continue

        aligned = recognizer.alignCrop(image, faces[0])
        feature = recognizer.feature(aligned)
        features.append(feature)

    if features:
        known_faces[child_folder.name] = features

print("Registered IDs:", list(known_faces.keys()))

if not known_faces:
    raise RuntimeError(
        "No usable reference faces found. "
        "Check the images in the known_faces folder."
    )

# ==================================================
# 5. ATTENDANCE TRACKING
# ==================================================

attendance_submitted = set()
last_attendance_attempt = {}


def submit_attendance(child_id):
    """Submit attendance for a recognized child."""

    if child_id == "UNKNOWN":
        return

    if child_id in attendance_submitted:
        return

    now = time.monotonic()
    previous_attempt = last_attendance_attempt.get(child_id, 0)

    if now - previous_attempt < RETRY_SECONDS:
        return

    last_attendance_attempt[child_id] = now

    try:
        response = requests.post(
            ATTENDANCE_URL,
            json={
                "child_id": child_id,
                "camera_id": CAMERA_ID,
            },
            timeout=API_TIMEOUT,
        )

        response.raise_for_status()
        result = response.json()

        attendance_submitted.add(child_id)

        print(
            f"[ATTENDANCE] {child_id}: "
            f"{result.get('message', 'Request successful')}"
        )

    except requests.RequestException as exc:
        print(f"[ATTENDANCE ERROR] {child_id}: {exc}")

    except ValueError as exc:
        print(f"[ATTENDANCE ERROR] Invalid API response: {exc}")


# ==================================================
# 6. UNKNOWN-PERSON EVENT LOGGING
# ==================================================

last_unknown_event_time = 0
unknown_detection_count = 0


def report_unknown_person(score):
    """Print an alert and save a rate-limited event to FastAPI."""

    global last_unknown_event_time, unknown_detection_count

    unknown_detection_count += 1
    now = time.monotonic()

    # Avoid sending an event for every video frame.
    if now - last_unknown_event_time < UNKNOWN_ALERT_COOLDOWN:
        return

    last_unknown_event_time = now

    print(
        f"[UNKNOWN PERSON DETECTED] "
        f"Similarity score: {score:.2f} | "
        f"Detections counted: {unknown_detection_count}"
    )

    # Heuristic only; this is NOT a calibrated probability.
    event_confidence = max(0.0, min(1.0, 1.0 - score))

    try:
        response = requests.post(
            EVENTS_URL,
            json={
                "event_type": "unknown_person",
                "camera_id": CAMERA_ID,
                "confidence": event_confidence,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "review_status": "pending_review",
            },
            timeout=API_TIMEOUT,
        )

        response.raise_for_status()
        result = response.json()

        print(
            "[EVENT SAVED] Unknown-person event saved to PostgreSQL. "
            f"Event ID: {result.get('event_id', 'saved')}"
        )

    except requests.RequestException as exc:
        print(f"[EVENT ERROR] Could not save unknown event: {exc}")

    except ValueError as exc:
        print(f"[EVENT ERROR] Invalid API response: {exc}")


# ==================================================
# 7. OPEN WEBCAM
# ==================================================

camera = cv2.VideoCapture(0)

if not camera.isOpened():
    raise RuntimeError("Could not open webcam. Check camera access.")

print("Saraathi face recognition started.")
print("Automatic attendance enabled.")
print("Unknown-person event logging enabled.")
print("Press Q to exit.")

# ==================================================
# 8. MAIN RECOGNITION LOOP
# ==================================================

try:
    while True:
        ok, frame = camera.read()

        if not ok:
            print("[WARNING] Could not read webcam frame.")
            break

        h, w = frame.shape[:2]
        detector.setInputSize((w, h))
        _, faces = detector.detect(frame)

        if faces is not None:
            for face in faces:
                aligned = recognizer.alignCrop(frame, face)
                feature = recognizer.feature(aligned)

                best_id = "UNKNOWN"
                best_score = -1.0

                # Compare the detected face with registered features.
                for child_id, references in known_faces.items():
                    for reference in references:
                        score = recognizer.match(
                            feature,
                            reference,
                            cv2.FaceRecognizerSF_FR_COSINE,
                        )

                        if score > best_score:
                            best_score = score
                            best_id = child_id

                # Classify and process the face.
                if best_score < SIMILARITY_THRESHOLD:
                    label = "UNKNOWN"
                    report_unknown_person(best_score)
                else:
                    label = best_id
                    submit_attendance(label)

                # Display the recognition result.
                x, y, bw, bh = map(int, face[:4])

                color = (
                    (0, 0, 255)
                    if label == "UNKNOWN"
                    else (0, 255, 0)
                )

                cv2.rectangle(
                    frame,
                    (x, y),
                    (x + bw, y + bh),
                    color,
                    2,
                )

                cv2.putText(
                    frame,
                    f"{label} ({best_score:.2f})",
                    (x, max(25, y - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    color,
                    2,
                )

        cv2.imshow("Saraathi - Face Recognition", frame)

        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

finally:
    camera.release()
    cv2.destroyAllWindows()
    print("Saraathi face recognition stopped.")
