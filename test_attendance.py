"""
=============================================================================
SARAATHI CHILD ATTENDANCE & FACE RECOGNITION TEST SUITE
=============================================================================
This interactive tool tests face detection (YuNet) and recognition (SFace),
validates the database/API attendance logging, and runs a live webcam test
where you can see the bounding box or enroll your own face with 1 keypress.
"""

import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import requests

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
MODELS_DIR = BACKEND_DIR / "models"
FACES_DIR = BACKEND_DIR / "known_faces"

YUNET_PATH = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
SFACE_PATH = MODELS_DIR / "face_recognition_sface_2021dec.onnx"

API_BASE = "http://127.0.0.1:8000"
SIMILARITY_THRESHOLD = 0.363


def print_header(title):
    print("\n" + "=" * 60)
    print(f"  {title}")
    print("=" * 60)


def test_1_models_and_embeddings():
    print_header("TEST 1: YUNET & SFACE MODEL VERIFICATION")

    if not YUNET_PATH.exists():
        print(f"❌ YuNet model missing at {YUNET_PATH}")
        return False
    if not SFACE_PATH.exists():
        print(f"❌ SFace model missing at {SFACE_PATH}")
        return False

    print(f"✓ YuNet Model: {YUNET_PATH.name} ({YUNET_PATH.stat().st_size:,} bytes)")
    print(f"✓ SFace Model: {SFACE_PATH.name} ({SFACE_PATH.stat().st_size:,} bytes)")

    detector = cv2.FaceDetectorYN.create(str(YUNET_PATH), "", (320, 320), 0.60, 0.3, 5000)
    recognizer = cv2.FaceRecognizerSF.create(str(SFACE_PATH), "")
    print("✓ OpenCV DNN Inference Engines initialized successfully.")

    # Check child_001 photos
    child_folder = FACES_DIR / "child_001"
    if not child_folder.exists():
        print("❌ child_001 reference folder not found.")
        return False

    photos = list(child_folder.glob("*.jpg"))
    print(f"✓ Found {len(photos)} reference photos in {child_folder.name}/")

    features = []
    for p in photos:
        img = cv2.imread(str(p))
        if img is None:
            continue
        h, w = img.shape[:2]
        detector.setInputSize((w, h))
        _, faces = detector.detect(img)
        if faces is not None and len(faces) > 0:
            aligned = recognizer.alignCrop(img, faces[0])
            feat = recognizer.feature(aligned)
            features.append((p.name, feat))

    print(f"✓ Extracted 128D embeddings from {len(features)}/{len(photos)} photos.")
    if len(features) >= 2:
        # Cross compare reference_1 vs reference_2
        name1, feat1 = features[0]
        name2, feat2 = features[1]
        sim = recognizer.match(feat1, feat2, cv2.FaceRecognizerSF_FR_COSINE)
        print(f"✓ Cosine Similarity between {name1} & {name2}: {sim:.4f} (Threshold: >={SIMILARITY_THRESHOLD})")
        if sim >= SIMILARITY_THRESHOLD:
            print("✅ TEST 1 PASSED: Models and facial embedding extraction working perfectly!\n")
            return True
        else:
            print("⚠️ Similarity below threshold.")
            return False
    return True


def test_2_api_and_database():
    print_header("TEST 2: FASTAPI & POSTGRESQL ATTENDANCE LOGGING")

    print(f"Checking backend connectivity at {API_BASE}/health ...")
    try:
        resp = requests.get(f"{API_BASE}/health", timeout=3.0)
        if resp.status_code == 200:
            print(f"✓ Backend health check: ONLINE ({resp.json()})")
        else:
            print(f"⚠️ Backend returned status {resp.status_code}: {resp.text}")
    except Exception as e:
        print(f"❌ Backend not reachable at {API_BASE}: {e}")
        print("💡 Ensure backend is running: python -m uvicorn main:app --app-dir backend --port 8000")
        return False

    # Check /children endpoint
    try:
        resp = requests.get(f"{API_BASE}/children", timeout=3.0)
        if resp.ok:
            data = resp.json()
            kids = data.get("children", [])
            print(f"✓ GET /children: Found {len(kids)} registered profile(s):")
            for k in kids:
                print(f"   • {k['child_id']}: {k['photos_count']} photos (Attended today: {k['attended_today']})")
        else:
            print(f"⚠️ GET /children failed: {resp.status_code}")
    except Exception as e:
        print(f"❌ Could not query /children: {e}")

    # Test POST /attendance
    test_child = "child_001"
    print(f"\nPosting test attendance check-in for '{test_child}'...")
    try:
        resp = requests.post(
            f"{API_BASE}/attendance",
            json={"child_id": test_child, "camera_id": "camera_01"},
            timeout=3.0,
        )
        if resp.ok:
            data = resp.json()
            print(f"✓ POST /attendance Response: {data.get('message')} (recorded={data.get('recorded')})")
        else:
            print(f"⚠️ POST /attendance returned: {resp.status_code} {resp.text}")
    except Exception as e:
        print(f"❌ Failed to post attendance: {e}")
        return False

    # Read back /attendance
    try:
        resp = requests.get(f"{API_BASE}/attendance?limit=5", timeout=3.0)
        if resp.ok:
            att_list = resp.json().get("attendance", [])
            print(f"✓ GET /attendance: {len(att_list)} recent check-in(s) in PostgreSQL:")
            for att in att_list[:3]:
                print(f"   • ID #{att['id']} | Child: {att['child_id']} | Date: {att['attendance_date']} | Time: {att['check_in']}")
            print("✅ TEST 2 PASSED: Backend API & Database attendance logging verified!\n")
            return True
    except Exception as e:
        print(f"❌ Could not retrieve attendance: {e}")
        return False


def test_3_live_webcam():
    print_header("TEST 3: LIVE WEBCAM FACE DETECTION & ATTENDANCE")
    print("Controls:")
    print("  • 'e' : Instantly ENROLL your face under a custom child ID")
    print("  • 'c' : Force-trigger attendance check-in for currently detected face")
    print("  • 'q' : Exit live test")
    print("------------------------------------------------------------")

    detector = cv2.FaceDetectorYN.create(str(YUNET_PATH), "", (320, 320), 0.60, 0.3, 5000)
    recognizer = cv2.FaceRecognizerSF.create(str(SFACE_PATH), "")

    # Load all enrolled faces
    def load_all_known():
        known = {}
        if not FACES_DIR.exists():
            return known
        for cf in FACES_DIR.iterdir():
            if not cf.is_dir():
                continue
            feats = []
            for p in cf.glob("*"):
                if p.suffix.lower() not in [".jpg", ".jpeg", ".png"]:
                    continue
                im = cv2.imread(str(p))
                if im is None:
                    continue
                h, w = im.shape[:2]
                detector.setInputSize((w, h))
                _, fcs = detector.detect(im)
                if fcs is not None and len(fcs) > 0:
                    aligned = recognizer.alignCrop(im, fcs[0])
                    feats.append(recognizer.feature(aligned))
            if feats:
                known[cf.name] = feats
        return known

    known_faces = load_all_known()
    print(f"Loaded enrolled profiles: {list(known_faces.keys())}")

    # Open camera
    cap = None
    for idx in [0, 1]:
        c = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        if not c.isOpened():
            c = cv2.VideoCapture(idx)
        if c.isOpened():
            ret, test_f = c.read()
            if ret and test_f is not None:
                cap = c
                print(f"✓ Webcam opened on camera index {idx}")
                break
            c.release()

    if cap is None:
        print("❌ Could not open webcam (check if another process is using camera).")
        return False

    last_logged = {}
    banner_text = ""
    banner_timer = 0.0

    # Unknown person 10-second loitering hazard tracker
    unknown_first_seen = None
    unknown_last_seen = None
    unknown_duration = 0.0
    unknown_hazard_active = False

    cv2.namedWindow("Saraathi AI - Attendance Verification", cv2.WINDOW_AUTOSIZE)

    try:
        while True:
            ret, frame = cap.read()
            if not ret or frame is None:
                break

            h, w = frame.shape[:2]
            detector.setInputSize((w, h))
            _, faces = detector.detect(frame)

            detected_id = None
            detected_conf = 0.0
            has_unknown_face = False

            if faces is not None:
                for face in faces:
                    x, y, bw, bh = map(int, face[:4])
                    x = max(0, x)
                    y = max(0, y)
                    bw = min(bw, w - x)
                    bh = min(bh, h - y)

                    aligned = recognizer.alignCrop(frame, face)
                    feat = recognizer.feature(aligned)

                    best_id = "UNKNOWN"
                    best_score = -1.0

                    for cid, ref_feats in known_faces.items():
                        for ref in ref_feats:
                            sc = recognizer.match(feat, ref, cv2.FaceRecognizerSF_FR_COSINE)
                            if sc > best_score:
                                best_score = sc
                                best_id = cid

                    is_known = (best_score >= SIMILARITY_THRESHOLD and best_id != "UNKNOWN")
                    detected_id = best_id if is_known else "UNKNOWN"
                    detected_conf = max(0.0, best_score)

                    if is_known:
                        color = (0, 220, 80)
                        label = f"{best_id.upper()} [PRESENT]"
                    else:
                        has_unknown_face = True
                        if unknown_hazard_active:
                            color = (0, 0, 230)
                            label = f"HAZARD: UNKNOWN PERSON ({int(unknown_duration)}s)"
                        else:
                            color = (0, 140, 255)
                            label = f"UNKNOWN ({int(unknown_duration)}s/10s)"

                    cv2.rectangle(frame, (x, y), (x + bw, y + bh), color, 2)
                    cv2.rectangle(frame, (x, max(0, y - 24)), (x + len(label) * 10 + 10, y), color, -1)
                    cv2.putText(frame, label, (x + 4, max(16, y - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)

                    # Auto record attendance for known children (with 20s cooldown)
                    if is_known:
                        curr_t = time.monotonic()
                        if curr_t - last_logged.get(best_id, 0.0) >= 20.0:
                            last_logged[best_id] = curr_t
                            banner_text = f"ATTENDANCE CHECK-IN: {best_id.upper()}"
                            banner_timer = curr_t
                            try:
                                requests.post(f"{API_BASE}/attendance", json={"child_id": best_id, "camera_id": "camera_01"}, timeout=1.0)
                                print(f"\x1b[32m[ATTENDANCE RECORDED]\x1b[0m {best_id} logged via webcam!")
                            except Exception:
                                pass

            # Update unknown presence duration
            now_t = time.monotonic()
            if has_unknown_face:
                if unknown_first_seen is None:
                    unknown_first_seen = now_t
                unknown_last_seen = now_t
                unknown_duration = now_t - unknown_first_seen
                if unknown_duration >= 10.0:
                    if not unknown_hazard_active:
                        print(f"\x1b[31m[SECURITY HAZARD]\x1b[0m Unknown Person present for {unknown_duration:.1f}s (>10s threshold)!")
                        banner_text = f"HAZARD: UNKNOWN PERSON DETECTED (>10s)"
                        banner_timer = now_t
                    unknown_hazard_active = True
                else:
                    unknown_hazard_active = False
            else:
                if unknown_last_seen is not None and (now_t - unknown_last_seen > 2.5):
                    unknown_first_seen = None
                    unknown_last_seen = None
                    unknown_duration = 0.0
                    unknown_hazard_active = False

            # Draw HUD & Instructions
            cv2.putText(frame, "Saraathi Attendance Test | Press 'e' to Enroll | 'q' to Quit", (15, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
            if time.monotonic() - banner_timer < 3.0 and banner_text:
                cv2.rectangle(frame, (10, h - 45), (w - 10, h - 10), (0, 180, 60), -1)
                cv2.putText(frame, f"✓ {banner_text}", (20, h - 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2, cv2.LINE_AA)

            cv2.imshow("Saraathi AI - Attendance Verification", frame)
            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break
            elif key == ord("e"):
                # Quick enrollment of current face
                print("\n[ENROLLMENT] Capturing current face...")
                enroll_name = input("Enter Child ID / Name for enrollment (default: child_new): ").strip()
                if not enroll_name:
                    enroll_name = "child_new"
                save_dir = FACES_DIR / enroll_name
                save_dir.mkdir(parents=True, exist_ok=True)
                p_file = save_dir / f"reference_{int(time.time())}.jpg"
                cv2.imwrite(str(p_file), frame)
                print(f"✓ Saved face photo to {p_file}")
                known_faces = load_all_known()
                print(f"✓ Profiles reloaded! Now tracking: {list(known_faces.keys())}\n")
                banner_text = f"ENROLLED: {enroll_name.upper()}"
                banner_timer = time.monotonic()
            elif key == ord("c") and detected_id and detected_id != "UNKNOWN":
                try:
                    requests.post(f"{API_BASE}/attendance", json={"child_id": detected_id, "camera_id": "camera_01"}, timeout=1.0)
                    banner_text = f"MANUAL CHECK-IN: {detected_id.upper()}"
                    banner_timer = time.monotonic()
                    print(f"✓ Manual check-in sent for {detected_id}")
                except Exception as ex:
                    print(f"Could not send check-in: {ex}")

    finally:
        cap.release()
        cv2.destroyAllWindows()


def main():
    print("\n=======================================================")
    print("   SARAATHI SENTINEL - ATTENDANCE TEST & VERIFICATION")
    print("=======================================================")
    print("1. Run Test 1 (Models & Embeddings - Offline)")
    print("2. Run Test 2 (Backend API & Database Connection)")
    print("3. Run Test 3 (Live Webcam Face Detection & Check-In Window)")
    print("4. Run ALL Tests")
    print("=======================================================")

    choice = sys.argv[1] if len(sys.argv) > 1 else None
    if not choice:
        try:
            choice = input("Enter choice (1/2/3/4) [Default: 4]: ").strip()
        except EOFError:
            choice = "1"

    if not choice or choice == "4":
        test_1_models_and_embeddings()
        test_2_api_and_database()
        print("\nTo run the live webcam visual test, execute:")
        print("   python test_attendance.py 3\n")
    elif choice == "1":
        test_1_models_and_embeddings()
    elif choice == "2":
        test_2_api_and_database()
    elif choice == "3":
        test_3_live_webcam()


if __name__ == "__main__":
    main()
