import base64
import hashlib
import secrets
import shutil
import time
from pathlib import Path

from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from database import engine
from notifications import (
    notify_account_holder,
    recent_notification_logs,
    update_client_gps,
    resolve_current_geo,
)


# ==================================================
# APPLICATION
# ==================================================


# In-memory session tracking for targeted notification routing
current_active_user: dict = {
    "email": None,
    "last_active": None
}
AUTO_RESOLVE_HIGH_CONFIDENCE = 0.65     # Detections >= 65% auto-resolve instantly
AUTO_ESCALATION_MINUTES = 15.0          # Detections < 65% unreviewed for 15 min auto-resolve

app = FastAPI(
    title="Saraathi Child Safety API",
    description="AI-based child safety event monitoring",
    version="1.2.0",
)


# ==================================================
# CORS CONFIGURATION
# ==================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# Static snapshots storage for captured hazard pictures
SNAPSHOTS_DIR = Path(__file__).resolve().parent / "snapshots"
SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/snapshots", StaticFiles(directory=str(SNAPSHOTS_DIR)), name="snapshots")


def ensure_db_schema():
    try:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE safety_events ADD COLUMN IF NOT EXISTS image_url TEXT;"))
    except Exception as e:
        print("[DB WARN] safety_events schema check:", e)

ensure_db_schema()


# ==================================================
# DATA MODELS
# ==================================================



class AuthRegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=150)
    password: str = Field(min_length=4, max_length=100)
    phone: str = Field(default="", max_length=20)

class AuthLoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=150)
    password: str = Field(min_length=4, max_length=100)

class ReviewRequest(BaseModel):
    recipient: str = Field(min_length=3, max_length=150, description="Email or Phone of the logged in user")

class SessionSyncRequest(BaseModel):
    email: str = Field(min_length=3, max_length=150)

class LocationUpdateRequest(BaseModel):
    latitude: float
    longitude: float
    location_name: Optional[str] = None

class DetectionEvent(BaseModel):
    event_type: Literal[
        "person_detected",
        "unknown_person",
        "fire_detected",
        "smoke_detected",
        "violence_detected",
    ]
    camera_id: str = Field(min_length=1, max_length=50)
    confidence: float = Field(ge=0, le=1)
    timestamp: datetime
    review_status: str = "pending_review"
    image_base64: Optional[str] = None
    image_url: Optional[str] = None


class HeartbeatRequest(BaseModel):
    camera_id: str = Field(min_length=1, max_length=50)


class AttendanceRequest(BaseModel):
    child_id: str = Field(min_length=1, max_length=100)
    camera_id: str = Field(
        default="camera_01",
        min_length=1,
        max_length=50,
    )


# ==================================================
# CAMERA HEARTBEAT STORAGE
# ==================================================

# In-memory storage; heartbeat information resets
# when the API process restarts.

camera_heartbeats: dict[str, datetime] = {}

HEARTBEAT_TIMEOUT_SECONDS = 30


# ==================================================
# HOME
# ==================================================

@app.get("/")
def home():
    return {
        "message": "Saraathi Child Safety API is running",
        "version": "1.2.0",
        "supported_events": [
            "person_detected",
            "unknown_person",
            "fire_detected",
            "smoke_detected",
            "violence_detected",
        ],
    }


# ==================================================
# DATABASE HEALTH CHECK
# ==================================================

@app.get("/health")
def health_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected",
        }

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Database connection failed",
        )


# ==================================================
# AUTO-ESCALATION HELPER FOR UNREVIEWED EVENTS (<65%)
# ==================================================

def check_and_auto_escalate(background_tasks: BackgroundTasks):
    """
    Checks for pending events < 65% confidence that have remained
    unreviewed for >= 15 minutes. Automatically resolves and dispatches
    the safety report to the active account holder.
    """
    recipient = current_active_user.get("email")
    if not recipient:
        # Strictly send only to the currently logged-in account holder
        return

    try:
        with engine.begin() as conn:
            # Find eligible events older than 15 minutes
            rows = conn.execute(text("""
                SELECT id, event_type, camera_id, confidence, event_timestamp
                FROM safety_events
                WHERE review_status = 'pending_review'
                  AND confidence < 0.65
                  AND event_timestamp <= (NOW() - INTERVAL '15 minutes')
            """)).mappings().all()

            for r in rows:
                conn.execute(
                    text("UPDATE safety_events SET review_status = 'auto_escalated_and_resolved' WHERE id = :id"),
                    {"id": r["id"]}
                )
                print(f"\x1b[33m[AUTO-ESCALATION 15-MIN TIMEOUT]\x1b[0m Auto-resolving event #{r['id']} ({r['event_type']}) and emailing {recipient}")
                background_tasks.add_task(
                    notify_account_holder,
                    recipient=recipient,
                    event_type=r["event_type"],
                    camera_id=r["camera_id"],
                    confidence=r["confidence"],
                    timestamp=r["event_timestamp"].isoformat(),
                )
    except Exception as e:
        print("[AUTO-ESCALATE ERROR]", e)


# ==================================================
# SAVE DETECTION EVENT (WITH HYBRID AUTOMATION)
# ==================================================

@app.post("/events")
def create_event(event: DetectionEvent, background_tasks: BackgroundTasks):
    """
    Saves detection events from the real-time AI engine.
    Hybrid Automation Policy:
    1. Confidence >= 65% (0.65): Immediately auto-resolved ('auto_reviewed')
       and an alert email is dispatched to the active account holder.
    2. Confidence < 65% (0.65): Stored as 'pending_review' for manual review,
       and automatically escalated & resolved if unreviewed after 15 minutes.
    """
    # Unknown person loitering hazard (>10s) must strictly be sent to review
    if event.event_type == "unknown_person":
        review_status = "pending_review"
        is_auto_resolved = False
    else:
        is_auto_resolved = (event.confidence >= AUTO_RESOLVE_HIGH_CONFIDENCE)
        review_status = "auto_reviewed" if is_auto_resolved else "pending_review"

    # Save captured picture if provided
    saved_image_url = event.image_url
    if event.image_base64 and event.image_base64.strip():
        try:
            raw_b64 = event.image_base64
            if "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]
            img_bytes = base64.b64decode(raw_b64)
            filename = f"unknown_person_{int(time.time())}_{secrets.token_hex(4)}.jpg"
            img_path = SNAPSHOTS_DIR / filename
            img_path.write_bytes(img_bytes)
            saved_image_url = f"/snapshots/{filename}"
            print(f"\x1b[35m[SNAPSHOT CAPTURED]\x1b[0m Saved unknown person photo: {saved_image_url}")
        except Exception as e:
            print("[WARN] Could not save snapshot image:", e)

    # Send email ONLY to the active logged-in user account
    recipient = current_active_user.get("email")

    try:
        with engine.begin() as connection:
            result = connection.execute(
                text("""
                    INSERT INTO safety_events (
                        event_type,
                        camera_id,
                        confidence,
                        event_timestamp,
                        review_status,
                        image_url
                    )
                    VALUES (
                        :event_type,
                        :camera_id,
                        :confidence,
                        :event_timestamp,
                        :review_status,
                        :image_url
                    )
                    RETURNING id, created_at, image_url
                """),
                {
                    "event_type": event.event_type,
                    "camera_id": event.camera_id,
                    "confidence": event.confidence,
                    "event_timestamp": event.timestamp,
                    "review_status": review_status,
                    "image_url": saved_image_url,
                },
            )

            row = result.mappings().one()

        print(f"\x1b[32m[EVENT STORED]\x1b[0m Saved event #{row['id']}: {event.event_type} ({event.confidence*100:.1f}%) -> Status: {review_status}")

        # If >= 65% auto-resolved and recipient is known, dispatch notification immediately
        if is_auto_resolved and recipient:
            print(f"\x1b[36m[HYBRID AUTO-RESOLVE ≥65%]\x1b[0m Auto-dispatched safety email to: {recipient}")
            background_tasks.add_task(
                notify_account_holder,
                recipient=recipient,
                event_type=event.event_type,
                camera_id=event.camera_id,
                confidence=event.confidence,
                timestamp=event.timestamp.isoformat(),
            )

        return {
            "message": "Detection event saved to PostgreSQL",
            "event_id": row["id"],
            "event": {
                **event.model_dump(mode="json"),
                "review_status": review_status,
                "image_url": saved_image_url,
            },
            "review_status": review_status,
            "image_url": saved_image_url,
            "created_at": row["created_at"].isoformat(),
        }

    except SQLAlchemyError as err:
        print("[DB ERROR in create_event]", err)
        raise HTTPException(
            status_code=503,
            detail="Could not save event to database",
        )


# ==================================================
# RETRIEVE DETECTION EVENTS
# ==================================================

@app.get("/events")
def list_events(
    limit: int = Query(default=50, ge=1, le=100),
    user: Optional[str] = Query(default=None),
):
    if user and user.strip():
        current_active_user["email"] = user.strip().lower()
        current_active_user["last_active"] = datetime.now(timezone.utc)
    try:
        with engine.connect() as connection:
            result = connection.execute(
                text("""
                    SELECT
                        id,
                        event_type,
                        camera_id,
                        confidence,
                        event_timestamp,
                        review_status,
                        created_at,
                        image_url
                    FROM safety_events
                    ORDER BY id DESC
                    LIMIT :limit
                """),
                {"limit": limit},
            )

            events = []

            for row in result.mappings():
                event_data = dict(row)

                event_data["event_timestamp"] = (
                    row["event_timestamp"].isoformat()
                )

                event_data["created_at"] = (
                    row["created_at"].isoformat()
                )

                events.append(event_data)

        return {
            "count": len(events),
            "events": events,
        }

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve events",
        )


# ==================================================
# MARK EVENT AS REVIEWED
# ==================================================

@app.patch("/events/{event_id}/review")
def review_event(
    event_id: int,
    background_tasks: BackgroundTasks,
    recipient: Optional[str] = Query(default=None),
):
    # Send email ONLY to the logged-in user
    target_recipient = (recipient.strip() if recipient else None) or current_active_user.get("email")
    try:
        with engine.begin() as connection:
            result = connection.execute(
                text("""
                    UPDATE safety_events
                    SET review_status = 'reviewed'
                    WHERE id = :event_id
                    RETURNING
                        id,
                        event_type,
                        camera_id,
                        confidence,
                        event_timestamp,
                        review_status,
                        created_at,
                        image_url
                """),
                {"event_id": event_id},
            )

            row = result.mappings().first()

            if row is None:
                raise HTTPException(
                    status_code=404,
                    detail="Detection event not found",
                )

        event_data = dict(row)

        event_data["event_timestamp"] = (
            row["event_timestamp"].isoformat()
        )

        event_data["created_at"] = (
            row["created_at"].isoformat()
        )

        # Send message to logged-in account holder upon review & resolution
        if target_recipient:
            background_tasks.add_task(
                notify_account_holder,
                recipient=target_recipient,
                event_type=row["event_type"],
                camera_id=row["camera_id"],
                confidence=row["confidence"],
                timestamp=row["event_timestamp"].isoformat(),
            )

        return {
            "message": "Event marked as reviewed",
            "event": event_data,
            "notified_recipient": target_recipient,
        }

    except HTTPException:
        raise

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Could not update event review status",
        )


# ==================================================
# RECEIVE AI ENGINE HEARTBEAT
# ==================================================

@app.post("/camera/heartbeat")
def receive_heartbeat(heartbeat: HeartbeatRequest):
    current_time = datetime.now(timezone.utc)

    camera_heartbeats[heartbeat.camera_id] = current_time

    return {
        "message": "Heartbeat received",
        "camera_id": heartbeat.camera_id,
        "status": "online",
        "last_heartbeat": current_time.isoformat(),
    }


# ==================================================
# CHECK CAMERA / AI ENGINE STATUS
# ==================================================

@app.get("/camera/status")
def get_camera_status(
    camera_id: str = Query(
        default="camera_01",
        min_length=1,
        max_length=50,
    ),
):
    last_heartbeat = camera_heartbeats.get(camera_id)

    if last_heartbeat is None:
        return {
            "camera_id": camera_id,
            "detector_status": "offline",
            "last_heartbeat": None,
            "seconds_since_heartbeat": None,
        }

    seconds_since_heartbeat = (
        datetime.now(timezone.utc) - last_heartbeat
    ).total_seconds()

    is_online = (
        seconds_since_heartbeat <= HEARTBEAT_TIMEOUT_SECONDS
    )

    return {
        "camera_id": camera_id,
        "detector_status": "online" if is_online else "offline",
        "last_heartbeat": last_heartbeat.isoformat(),
        "seconds_since_heartbeat": round(
            seconds_since_heartbeat, 1
        ),
    }


# ==================================================
# RECORD CHILD ATTENDANCE
# ==================================================

@app.post("/attendance")
def record_attendance(attendance: AttendanceRequest):
    try:
        with engine.begin() as connection:
            result = connection.execute(
                text("""
                    INSERT INTO child_attendance
                        (child_id, attendance_date, camera_id)
                    VALUES
                        (:child_id, CURRENT_DATE, :camera_id)
                    ON CONFLICT (child_id, attendance_date)
                    DO NOTHING
                    RETURNING
                        id,
                        child_id,
                        attendance_date,
                        check_in,
                        camera_id
                """),
                {
                    "child_id": attendance.child_id,
                    "camera_id": attendance.camera_id,
                },
            )

            row = result.mappings().first()

            if row is None:
                return {
                    "message": "Attendance already recorded today",
                    "child_id": attendance.child_id,
                    "recorded": False,
                }

            return {
                "message": "Attendance recorded",
                "recorded": True,
                "attendance": {
                    "id": row["id"],
                    "child_id": row["child_id"],
                    "attendance_date": (
                        row["attendance_date"].isoformat()
                    ),
                    "check_in": row["check_in"].isoformat(),
                    "camera_id": row["camera_id"],
                },
            }

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Could not save attendance",
        )


# ==================================================
# RETRIEVE CHILD ATTENDANCE
# ==================================================

@app.get("/attendance")
def list_attendance(
    limit: int = Query(default=50, ge=1, le=100),
):
    try:
        with engine.connect() as connection:
            result = connection.execute(
                text("""
                    SELECT
                        id,
                        child_id,
                        attendance_date,
                        check_in,
                        camera_id
                    FROM child_attendance
                    ORDER BY check_in DESC
                    LIMIT :limit
                """),
                {"limit": limit},
            )

            records = [
                {
                    "id": row["id"],
                    "child_id": row["child_id"],
                    "attendance_date": (
                        row["attendance_date"].isoformat()
                    ),
                    "check_in": row["check_in"].isoformat(),
                    "camera_id": row["camera_id"],
                }
                for row in result.mappings()
            ]

        return {
            "count": len(records),
            "attendance": records,
        }

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve attendance",
        )


# ==================================================
# DELETE CHILD ATTENDANCE RECORD
# ==================================================

@app.delete("/attendance/{record_id}")
def delete_attendance_record(record_id: int):
    try:
        with engine.begin() as connection:
            result = connection.execute(
                text("DELETE FROM child_attendance WHERE id = :id RETURNING id, child_id"),
                {"id": record_id},
            )
            deleted_row = result.mappings().first()
            if not deleted_row:
                raise HTTPException(status_code=404, detail="Attendance record not found.")

            return {
                "status": "success",
                "message": f"Attendance log #{record_id} for {deleted_row['child_id']} deleted.",
                "deleted_id": deleted_row["id"],
                "child_id": deleted_row["child_id"],
            }
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail=f"Database error deleting record: {exc}")


@app.delete("/attendance")
def clear_attendance_logs(child_id: Optional[str] = Query(default=None)):
    try:
        with engine.begin() as connection:
            if child_id:
                result = connection.execute(
                    text("DELETE FROM child_attendance WHERE child_id = :child_id RETURNING id"),
                    {"child_id": child_id},
                )
            else:
                result = connection.execute(
                    text("DELETE FROM child_attendance RETURNING id")
                )
            deleted_count = len(result.fetchall())
            return {
                "status": "success",
                "deleted_count": deleted_count,
                "message": f"Deleted {deleted_count} attendance log(s)" + (f" for {child_id}" if child_id else "."),
            }
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail=f"Database error clearing logs: {exc}")

# ==================================================
# REGISTERED CHILDREN MANAGEMENT & ENROLLMENT
# ==================================================

KNOWN_FACES_DIR = Path(__file__).resolve().parent / "known_faces"
KNOWN_FACES_DIR.mkdir(parents=True, exist_ok=True)

class ChildEnrollRequest(BaseModel):
    child_id: str = Field(min_length=2, max_length=50)
    image_base64: Optional[str] = None

@app.get("/children")
def list_children():
    children = []
    attended_ids = set()
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT DISTINCT child_id FROM child_attendance WHERE attendance_date = CURRENT_DATE")).scalars().all()
            attended_ids = set(rows)
    except Exception:
        pass

    if KNOWN_FACES_DIR.exists():
        for f in sorted(KNOWN_FACES_DIR.iterdir()):
            if f.is_dir():
                photos = [p for p in f.glob("*") if p.suffix.lower() in [".jpg", ".jpeg", ".png"]]
                children.append({
                    "child_id": f.name,
                    "photos_count": len(photos),
                    "attended_today": f.name in attended_ids,
                })
    return {"count": len(children), "children": children}

@app.post("/children/enroll")
def enroll_child(req: ChildEnrollRequest):
    clean_id = "".join(c for c in req.child_id.strip() if c.isalnum() or c in "_-")
    if not clean_id:
        raise HTTPException(status_code=400, detail="Invalid child ID")

    child_dir = KNOWN_FACES_DIR / clean_id
    child_dir.mkdir(parents=True, exist_ok=True)

    saved_photo = False
    if req.image_base64 and req.image_base64.strip():
        try:
            raw_b64 = req.image_base64
            if "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]
            img_bytes = base64.b64decode(raw_b64)
            existing_count = len(list(child_dir.glob("reference_*.jpg")))
            out_file = child_dir / f"reference_{existing_count + 1}.jpg"
            out_file.write_bytes(img_bytes)
            saved_photo = True
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not save face photo: {e}")

    return {
        "status": "success",
        "message": f"Child {clean_id} enrolled successfully",
        "child_id": clean_id,
        "photo_saved": saved_photo,
        "total_photos": len(list(child_dir.glob("*.jpg"))),
    }

@app.delete("/children/{child_id}")
def delete_child(child_id: str):
    clean_id = "".join(c for c in child_id.strip() if c.isalnum() or c in "_-")
    child_dir = KNOWN_FACES_DIR / clean_id
    if child_dir.exists():
        shutil.rmtree(child_dir)
        try:
            with engine.begin() as conn:
                conn.execute(
                    text("DELETE FROM child_attendance WHERE child_id = :child_id"),
                    {"child_id": clean_id}
                )
        except Exception as e:
            print(f"[WARN] Error clearing attendance records for {clean_id}: {e}")
        return {"status": "success", "message": f"Child {clean_id} and associated attendance logs deleted."}
    raise HTTPException(status_code=404, detail="Child not found.")

# ==================================================
# NOTIFICATION AUDIT LOGS
# ==================================================

@app.get("/notifications")
def get_notifications():
    return {
        "count": len(recent_notification_logs),
        "notifications": recent_notification_logs,
    }


# ==================================================
# USER AUTHENTICATION & SECURE CREDENTIAL STORAGE
# ==================================================

def init_users_table():
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    email VARCHAR(150) UNIQUE NOT NULL,
                    password_hash VARCHAR(256) NOT NULL,
                    phone VARCHAR(50),
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                );
            """))
    except Exception as e:
        print("[DB WARN] Could not init users table:", e)

init_users_table()

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()

@app.post("/auth/register")
def register_user(req: AuthRegisterRequest):
    pwd_hash = hash_password(req.password)
    try:
        with engine.begin() as conn:
            # Check existing
            existing = conn.execute(
                text("SELECT id FROM users WHERE email = :email"),
                {"email": req.email.strip().lower()}
            ).first()
            if existing:
                raise HTTPException(status_code=400, detail="An account with this email already exists.")

            conn.execute(
                text("""
                    INSERT INTO users (email, password_hash, phone)
                    VALUES (:email, :pwd_hash, :phone)
                """),
                {
                    "email": req.email.strip().lower(),
                    "pwd_hash": pwd_hash,
                    "phone": req.phone.strip()
                }
            )
        # Reset database for fresh account and set active user
        clean_email = req.email.strip().lower()
        try:
            with engine.begin() as reset_conn:
                reset_conn.execute(text("DELETE FROM safety_events;"))
                reset_conn.execute(text("DELETE FROM child_attendance;"))
            recent_notification_logs.clear()
        except Exception as err:
            print("[WARN] Session reset error on register:", err)

        current_active_user["email"] = clean_email
        current_active_user["last_active"] = datetime.now(timezone.utc)
        print(f"\x1b[32m[REGISTER SUCCESS]\x1b[0m Logged in as: {clean_email}")

        return {"status": "success", "message": "Account registered successfully. Fresh database initialized.", "email": clean_email, "data_reset": True}
    except HTTPException:
        raise
    except SQLAlchemyError as err:
        raise HTTPException(status_code=500, detail="Database error during registration.")




# ==================================================
# SESSION RESET (NEW DATABASE PER LOGIN)
# ==================================================

@app.post("/events/reset")
def reset_events():
    """Resets safety events and notifications for a clean session."""
    try:
        with engine.begin() as conn:
            conn.execute(text("TRUNCATE TABLE safety_events RESTART IDENTITY CASCADE;"))
            conn.execute(text("TRUNCATE TABLE child_attendance RESTART IDENTITY CASCADE;"))
        recent_notification_logs.clear()
        return {"status": "success", "message": "All previous detection data cleared. Starting fresh database session."}
    except SQLAlchemyError as e:
        print("[DB WARN] Truncate failed, using DELETE:", e)
        try:
            with engine.begin() as conn:
                conn.execute(text("DELETE FROM safety_events;"))
                conn.execute(text("DELETE FROM child_attendance;"))
            recent_notification_logs.clear()
            return {"status": "success", "message": "All detection records deleted. Fresh database active."}
        except SQLAlchemyError:
            raise HTTPException(status_code=500, detail="Could not reset events table.")

@app.post("/auth/login")
def login_user(req: AuthLoginRequest):
    pwd_hash = hash_password(req.password)
    try:
        with engine.connect() as conn:
            user = conn.execute(
                text("SELECT id, email, password_hash FROM users WHERE email = :email"),
                {"email": req.email.strip().lower()}
            ).mappings().first()

            if not user or user["password_hash"] != pwd_hash:
                raise HTTPException(status_code=401, detail="Invalid email or password.")

        # Reset database for fresh session on login
        try:
            with engine.begin() as reset_conn:
                reset_conn.execute(text("DELETE FROM safety_events;"))
                reset_conn.execute(text("DELETE FROM child_attendance;"))
            recent_notification_logs.clear()
            print(f"[SESSION RESET] Fresh database initialized for {user['email']}.")
            current_active_user["email"] = user["email"]
            current_active_user["last_active"] = datetime.now(timezone.utc)
            print(f"[ACTIVE USER] Logged in: {user['email']}")
        except Exception as err:
            print("[WARN] Session reset error on login:", err)

        return {
            "status": "success",
            "message": "Login successful. Fresh database initialized.",
            "email": user["email"],
            "data_reset": True
        }
    except HTTPException:
        raise
    except SQLAlchemyError:
        raise HTTPException(status_code=500, detail="Database connection error during login.")

@app.post("/events/check-auto-escalate")
def run_auto_escalate(background_tasks: BackgroundTasks):
    background_tasks.add_task(check_and_auto_escalate, background_tasks=background_tasks)
    return {"status": "success", "message": "Auto-escalation check queued."}


# ==================================================
# LIVE BROWSER LOCATION & SESSION SYNCHRONIZATION
# ==================================================

@app.post("/auth/session")
def sync_session(req: SessionSyncRequest):
    """Syncs the currently logged-in account holder from the frontend."""
    clean_email = req.email.strip().lower()
    current_active_user["email"] = clean_email
    current_active_user["last_active"] = datetime.now(timezone.utc)
    print(f"\x1b[32m[SESSION SYNCED]\x1b[0m Active account holder set to: {clean_email}")
    return {"status": "success", "active_user": clean_email}


@app.post("/auth/logout")
def logout_user():
    """Clears the active session on logout."""
    cleared = current_active_user.get("email")
    current_active_user["email"] = None
    current_active_user["last_active"] = None
    print(f"\x1b[33m[LOGOUT]\x1b[0m Logged out user: {cleared}. Notifications cleared.")
    return {"status": "success", "message": "User logged out."}


@app.post("/camera/location")
def update_location(req: LocationUpdateRequest):
    """Updates device GPS coordinates and street address from the browser."""
    geo = update_client_gps(req.latitude, req.longitude, req.location_name)
    return {"status": "success", "geo": geo}


@app.get("/camera/location")
def get_location():
    """Retrieves current resolved location and Google Maps URL."""
    return {"status": "success", "geo": resolve_current_geo()}
