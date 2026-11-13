import argparse
import sys
import cv2
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODEL_DIR = BASE_DIR / "models"
FACES_DIR = BASE_DIR / "known_faces"

YUNET_MODEL = MODEL_DIR / "face_detection_yunet_2023mar.onnx"

if not YUNET_MODEL.exists():
    raise FileNotFoundError(f"Missing YuNet model: {YUNET_MODEL}")

parser = argparse.ArgumentParser(description="Saraathi Child Face Enrollment")
parser.add_argument("--id", dest="child_id", default=None, help="Child ID (e.g., child_002, Aarav)")
parser.add_argument("--source", default=None, help="Camera index (0 or 1)")
args = parser.parse_args()

child_id = args.child_id
if not child_id:
    try:
        child_id = input("Enter authorized child's ID/Name (example: child_002): ").strip()
    except EOFError:
        child_id = "child_test"

# Sanitize folder name
clean_id = "".join(c for c in child_id if c.isalnum() or c in "_-").strip()
if not clean_id:
    clean_id = f"child_{int(cv2.getTickCount()) % 1000:03d}"

child_folder = FACES_DIR / clean_id
child_folder.mkdir(parents=True, exist_ok=True)

detector = cv2.FaceDetectorYN.create(
    str(YUNET_MODEL), "", (320, 320), 0.60, 0.3, 5000
)

camera = None
sources = [int(args.source)] if args.source is not None else [0, 1]
for s in sources:
    cap = cv2.VideoCapture(s, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(s)
    if cap.isOpened():
        ret, test_f = cap.read()
        if ret and test_f is not None:
            camera = cap
            break
        cap.release()

if camera is None or not camera.isOpened():
    print("ERROR: Could not open webcam.")
    sys.exit(1)

saved = 0
MAX_IMAGES = 5

print(f"\n[ENROLLING] Child ID: {clean_id}")
print("Center the face in the camera frame.")
print("Press SPACE to capture a clear reference photo.")
print("Press Q to quit.\n")

try:
    while saved < MAX_IMAGES:
        ok, frame = camera.read()
        if not ok or frame is None:
            break

        h, w = frame.shape[:2]
        detector.setInputSize((w, h))
        _, faces = detector.detect(frame)

        display = frame.copy()
        face_count = 0 if faces is None else len(faces)

        if faces is not None:
            for face in faces:
                x, y, bw, bh = map(int, face[:4])
                x = max(0, x)
                y = max(0, y)
                bw = min(bw, w - x)
                bh = min(bh, h - y)
                cv2.rectangle(display, (x, y), (x + bw, y + bh), (0, 255, 0), 2)

        # Status text
        cv2.putText(
            display,
            f"Enrolling: {clean_id} | Saved: {saved}/{MAX_IMAGES}",
            (15, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (0, 255, 255),
            2,
        )
        cv2.putText(
            display,
            "SPACE: Capture photo | Q: Exit",
            (15, 60),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            2,
        )

        cv2.imshow("Saraathi - Face Enrollment", display)
        key = cv2.waitKey(1) & 0xFF

        if key == ord("q"):
            break

        if key == 32:  # Spacebar
            if face_count != 1:
                print("WARNING: Please ensure exactly one clear face is centered.")
                continue

            output = child_folder / f"reference_{saved + 1}.jpg"
            if cv2.imwrite(str(output), frame):
                saved += 1
                print(f"✓ Saved {output.name} ({saved}/{MAX_IMAGES})")

    print(f"\nEnrollment complete! {saved} photos saved for {clean_id}.")

finally:
    camera.release()
    cv2.destroyAllWindows()
