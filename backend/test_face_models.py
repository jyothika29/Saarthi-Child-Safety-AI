
from pathlib import Path
import cv2

MODEL_DIR = Path(__file__).parent / "models"

yunet = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
sface = MODEL_DIR / "face_recognition_sface_2021dec.onnx"

print("YuNet file found:", yunet.is_file())
print("SFace file found:", sface.is_file())

if not yunet.is_file() or not sface.is_file():
    print("ERROR: Check the filenames and models folder.")
    raise SystemExit(1)

try:
    detector = cv2.FaceDetectorYN.create(
        str(yunet), "", (320, 320)
    )
    recognizer = cv2.FaceRecognizerSF.create(
        str(sface), ""
    )
    print("YuNet initialized:", detector is not None)
    print("SFace initialized:", recognizer is not None)
    print("MODEL VERIFICATION COMPLETE")
except cv2.error as error:
    print("Model initialization failed:", error)
