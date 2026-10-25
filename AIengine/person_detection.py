
import cv2
import requests
import time
from datetime import datetime, timezone
from ultralytics import YOLO


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

BASE_API_URL = "http://127.0.0.1:8000"
EVENTS_URL = f"{BASE_API_URL}/events"
HEARTBEAT_URL = f"{BASE_API_URL}/camera/heartbeat"

CAMERA_ID = "camera_01"

DETECTION_COOLDOWN_SECONDS = 10
HEARTBEAT_INTERVAL_SECONDS = 10


# --------------------------------------------------
# LOAD YOLO MODEL
# --------------------------------------------------

print("Loading YOLO model...")

model = YOLO("yolo26n.pt")


# --------------------------------------------------
# OPEN WEBCAM
# --------------------------------------------------

camera = cv2.VideoCapture(0)

if not camera.isOpened():
    print("ERROR: Could not open webcam.")
    raise SystemExit(1)


# --------------------------------------------------
# INITIALIZE TIMERS
# --------------------------------------------------

last_event_time = 0.0
last_heartbeat_time = 0.0

print("Saraathi AI detection started.")
print("Press Q to exit.")


# --------------------------------------------------
# MAIN DETECTION LOOP
# --------------------------------------------------

try:
    while True:
        current_time = time.monotonic()

        # ------------------------------------------
        # SEND HEARTBEAT PERIODICALLY
        # ------------------------------------------

        if (
            current_time - last_heartbeat_time
            >= HEARTBEAT_INTERVAL_SECONDS
        ):
            try:
                heartbeat_response = requests.post(
                    HEARTBEAT_URL,
                    json={"camera_id": CAMERA_ID},
                    timeout=3,
                )

                if heartbeat_response.status_code == 200:
                    print(
                        "Heartbeat:",
                        heartbeat_response.json()["status"],
                    )
                    last_heartbeat_time = current_time
                else:
                    print(
                        "Heartbeat API error:",
                        heartbeat_response.status_code,
                        heartbeat_response.text,
                    )

            except requests.RequestException as error:
                print("Heartbeat failed:", error)

        # ------------------------------------------
        # READ WEBCAM FRAME
        # ------------------------------------------

        success, frame = camera.read()

        if not success:
            print("ERROR: Could not read webcam frame.")
            break

        # ------------------------------------------
        # RUN YOLO PERSON DETECTION
        # ------------------------------------------

        results = model.predict(
            source=frame,
            classes=[0],
            conf=0.45,
            imgsz=640,
            verbose=False,
        )

        annotated_frame = results[0].plot()
        boxes = results[0].boxes

        # ------------------------------------------
        # SEND DETECTION EVENT
        # ------------------------------------------

        if boxes is not None and len(boxes) > 0:
            confidence = float(boxes.conf.max().item())

            current_time = time.monotonic()

            if (
                current_time - last_event_time
                >= DETECTION_COOLDOWN_SECONDS
            ):
                event = {
                    "event_type": "person_detected",
                    "camera_id": CAMERA_ID,
                    "confidence": confidence,
                    "timestamp": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "review_status": "pending_review",
                }

                try:
                    response = requests.post(
                        EVENTS_URL,
                        json=event,
                        timeout=3,
                    )

                    if response.status_code == 200:
                        print(
                            "Detection event saved:",
                            response.json(),
                        )
                        last_event_time = current_time
                    else:
                        print(
                            "Event API error:",
                            response.status_code,
                            response.text,
                        )

                except requests.RequestException as error:
                    print("Could not reach FastAPI:", error)

        # ------------------------------------------
        # DISPLAY DETECTION WINDOW
        # ------------------------------------------

        cv2.imshow(
            "Saraathi - AI Person Detection",
            annotated_frame,
        )

        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

finally:
    camera.release()
    cv2.destroyAllWindows()
    print("Saraathi AI detection stopped.")
