import cv2
from pathlib import Path

# Model paths
MODEL_DIR = Path(__file__).parent / "models"
YUNET_MODEL = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
SFACE_MODEL = MODEL_DIR / "face_recognition_sface_2021dec.onnx"

# Check model files
if not YUNET_MODEL.exists() or not SFACE_MODEL.exists():
    raise FileNotFoundError("Face models missing. Check backend/models/")

# Initialize AI models
detector = cv2.FaceDetectorYN.create(
    str(YUNET_MODEL),
    "",
    (320, 320),
    0.60,
    0.3,
    5000,
)

recognizer = cv2.FaceRecognizerSF.create(
    str(SFACE_MODEL),
    "",
)

# Open webcam (auto-detect index 0 or 1)
camera = None
for idx in [0, 1]:
    cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(idx)
    if cap.isOpened():
        ret, test_f = cap.read()
        if ret and test_f is not None:
            camera = cap
            print(f"Connected to webcam {idx}")
            break
        cap.release()

if camera is None or not camera.isOpened():
    raise RuntimeError("Could not open webcam.")

print("Saraathi face detection started.")
print("Press Q to exit.")

try:
    while True:
        success, frame = camera.read()

        if not success:
            print("Could not read webcam frame.")
            break

        height, width = frame.shape[:2]

        # YuNet requires the current frame dimensions
        detector.setInputSize((width, height))

        # Detect faces
        _, faces = detector.detect(frame)

        face_count = 0

        if faces is not None:
            face_count = len(faces)

            for face in faces:
                x, y, w, h = map(int, face[:4])

                # Keep bounding box inside the frame
                x = max(0, x)
                y = max(0, y)
                w = min(w, width - x)
                h = min(h, height - y)

                cv2.rectangle(
                    frame,
                    (x, y),
                    (x + w, y + h),
                    (0, 255, 0),
                    2,
                )

                cv2.putText(
                    frame,
                    "FACE DETECTED",
                    (x, max(25, y - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (0, 255, 0),
                    2,
                )

        cv2.putText(
            frame,
            f"Faces detected: {face_count}",
            (20, 35),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (0, 255, 255),
            2,
        )

        cv2.imshow("Saraathi - Face Detection", frame)

        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

finally:
    camera.release()
    cv2.destroyAllWindows()
    print("Saraathi face detection stopped.")
