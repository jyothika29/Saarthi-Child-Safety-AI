
import cv2

camera = cv2.VideoCapture(0)

if not camera.isOpened():
    print("ERROR: Webcam could not be opened.")
    print("Try changing VideoCapture(0) to VideoCapture(1).")
    raise SystemExit(1)

print("Webcam connected successfully!")
print("Press Q to close the camera window.")

while True:
    success, frame = camera.read()

    if not success:
        print("ERROR: Unable to read camera frame.")
        break

    cv2.imshow("Saraathi - Webcam Test", frame)

    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

camera.release()
cv2.destroyAllWindows()
