
import cv2
from pathlib import Path

BASE_DIR = Path(__file__).parent
MODEL_DIR = BASE_DIR / "models"
FACES_DIR = BASE_DIR / "known_faces"

YUNET_MODEL = MODEL_DIR / "face_detection_yunet_2023mar.onnx"

if not YUNET_MODEL.exists():
    raise FileNotFoundError(f"Missing model: {YUNET_MODEL}")

child_id = input(
    "Enter an authorized child's internal ID (example: child_001): "
).strip()

# Keep folder names safe and simple
if not child_id or not all(
    c.isalnum() or c in "_-" for c in child_id
):
    raise ValueError("Use only letters, numbers, _ or -.")

child_folder = FACES_DIR / child_id

if child_folder.exists() and any(child_folder.iterdir()):
    raise FileExistsError(
        "This ID already has reference images. "
        "Use a new ID or manage the existing images first."
    )

child_folder.mkdir(parents=True, exist_ok=True)

detector = cv2.FaceDetectorYN.create(
    str(YUNET_MODEL), "", (320, 320), 0.85, 0.3, 5000
)

camera = cv2.VideoCapture(0)

if not camera.isOpened():
    raise RuntimeError("Could not open webcam.")

saved = 0
MAX_IMAGES = 5

print("Center the face in the camera.")
print("Press SPACE to save a clear face image.")
print("Press Q to quit.")

try:
    while saved < MAX_IMAGES:
        ok, frame = camera.read()
        if not ok:
            print("Could not read webcam.")
            break

        height, width = frame.shape[:2]
        detector.setInputSize((width, height))
        _, faces = detector.detect(frame)

        display = frame.copy()
        face_count = 0 if faces is None else len(faces)

        if faces is not None:
            for face in faces:
                x, y, w, h = map(int, face[:4])
                cv2.rectangle(
                    display, (x, y), (x + w, y + h),
                    (0, 255, 0), 2
                )

        cv2.putText(
            display,
            f"Faces: {face_count} | Saved: {saved}/{MAX_IMAGES}",
            (15, 30), cv2.FONT_HERSHEY_SIMPLEX,
            0.65, (0, 255, 255), 2
        )
        cv2.putText(
            display, "SPACE: capture | Q: quit",
            (15, 60), cv2.FONT_HERSHEY_SIMPLEX,
            0.6, (255, 255, 255), 2
        )

        cv2.imshow("Saraathi - Face Enrollment", display)
        key = cv2.waitKey(1) & 0xFF

        if key == ord("q"):
            break

        if key == 32:
            if face_count != 1:
                print("Ensure exactly one face is visible.")
                continue

            output = child_folder / f"reference_{saved + 1}.jpg"

            if cv2.imwrite(str(output), frame):
                saved += 1
                print(f"Saved {output.name} ({saved}/{MAX_IMAGES})")

finally:
    camera.release()
    cv2.destroyAllWindows()

print(f"Enrollment images saved: {saved}")
print(f"Location: {child_folder}")
