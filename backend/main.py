import base64
import hashlib
import os
import secrets
import shutil
import tempfile
import time
from io import BytesIO
from pathlib import Path

from datetime import datetime, timezone, timedelta
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query, BackgroundTasks, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import requests
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.formparser import parse_form_data

from database import engine, init_db
from notifications import (
    notify_account_holder,
    recent_notification_logs,
    update_client_gps,
    resolve_current_geo,
)
from video_analyzer import analyze_video_file, DEFAULT_THRESHOLD


def to_iso(val):
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


# ==================================================
# APPLICATION
# ==================================================


# In-memory session tracking for targeted notification routing
current_active_user: dict = {
    "email": None,
    "role": "admin",
    "full_name": None,
    "last_active": None,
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
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Filename"],
)

# Static snapshots storage for captured hazard pictures
SNAPSHOTS_DIR = Path(__file__).resolve().parent / "snapshots"
SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/snapshots", StaticFiles(directory=str(SNAPSHOTS_DIR)), name="snapshots")

# Serve known_faces reference photos so the frontend can preview enrolled images
KNOWN_FACES_STATIC_DIR = Path(__file__).resolve().parent / "known_faces"
KNOWN_FACES_STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/known_faces", StaticFiles(directory=str(KNOWN_FACES_STATIC_DIR)), name="known_faces")

# Built React frontend directory for single-port production / cloud hosting
FRONTEND_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if (FRONTEND_DIST_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")), name="frontend_assets")

STREAM_INTERNAL_URL = os.getenv("STREAM_INTERNAL_URL", "http://127.0.0.1:8001").rstrip("/")


def ensure_db_schema():
    try:
        init_db()
        seed_admin_email = os.getenv("SAARTHI_ADMIN_EMAIL", "").strip().lower()
        seed_admin_pwd = os.getenv("SAARTHI_ADMIN_PASSWORD", "").strip()
        seed_admin_name = os.getenv("SAARTHI_ADMIN_NAME", "Admin").strip()
        if seed_admin_email and seed_admin_pwd:
            with engine.begin() as conn:
                existing = conn.execute(
                    text("SELECT id FROM users WHERE email = :email"),
                    {"email": seed_admin_email},
                ).first()
                if not existing:
                    pwd_hash = hashlib.sha256(seed_admin_pwd.encode("utf-8")).hexdigest()
                    conn.execute(
                        text("""
                            INSERT INTO users (email, password_hash, phone, full_name, role, receives_alerts)
                            VALUES (:email, :pwd_hash, '', :full_name, 'admin', 0)
                        """),
                        {"email": seed_admin_email, "pwd_hash": pwd_hash, "full_name": seed_admin_name},
                    )
    except Exception as e:
        print("[DB WARN] Database schema initialization:", e)

ensure_db_schema()


# ==================================================
# DATA MODELS
# ==================================================



class AuthRegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=150)
    password: str = Field(min_length=4, max_length=100)
    phone: str = Field(default="", max_length=20)
    full_name: str = Field(default="", max_length=120)
    role: Literal["admin", "guardian", "parent", "principal"] = "guardian"

class AuthLoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=150)
    password: str = Field(min_length=4, max_length=100)

class ReviewRequest(BaseModel):
    recipient: str = Field(min_length=3, max_length=150, description="Email or Phone of the logged in user")

class SessionSyncRequest(BaseModel):
    email: str = Field(min_length=3, max_length=150)
    role: Optional[str] = None
    full_name: Optional[str] = None

class RecipientCreateRequest(BaseModel):
    name: str = Field(default="", max_length=120)
    email: str = Field(min_length=5, max_length=150)
    role: Literal["guardian", "parent", "principal"] = "guardian"
    phone: str = Field(default="", max_length=20)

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
# HOME & SINGLE-PORT FRONTEND / STREAM PROXY
# ==================================================

@app.get("/api/info")
def api_info():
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


@app.get("/")
def home():
    index_file = FRONTEND_DIST_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return api_info()


@app.get("/favicon.svg")
def serve_favicon():
    fav = FRONTEND_DIST_DIR / "favicon.svg"
    if fav.exists():
        return FileResponse(str(fav), media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="Favicon not found")


@app.get("/icons.svg")
def serve_icons_svg():
    icons = FRONTEND_DIST_DIR / "icons.svg"
    if icons.exists():
        return FileResponse(str(icons), media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="Icons not found")


@app.get("/stream/stream_health")
def proxy_stream_health():
    try:
        resp = requests.get(f"{STREAM_INTERNAL_URL}/stream_health", timeout=1.5)
        if resp.ok:
            return resp.json()
    except Exception:
        pass
    return {
        "service": "SAARTHI Cloud / Standby",
        "stream_ready": False,
        "cloud_mode": True,
    }


@app.get("/stream/video_feed")
def proxy_video_feed():
    try:
        upstream = requests.get(f"{STREAM_INTERNAL_URL}/video_feed", stream=True, timeout=3.0)
        if upstream.ok:
            return StreamingResponse(
                upstream.iter_content(chunk_size=4096),
                media_type=upstream.headers.get("content-type", "multipart/x-mixed-replace; boundary=frame"),
                headers={"Cache-Control": "no-cache"},
            )
    except Exception:
        pass
    raise HTTPException(status_code=503, detail="Live camera stream not attached in this environment.")


@app.post("/stream/switch_camera")
def proxy_switch_camera(camera_id: str = "camera_01"):
    try:
        resp = requests.post(
            f"{STREAM_INTERNAL_URL}/switch_camera",
            params={"camera_id": camera_id},
            timeout=2.0,
        )
        if resp.ok:
            return resp.json()
    except Exception:
        pass
    return {"status": "standby", "camera_id": camera_id}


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
            "dialect": engine.dialect.name,
        }

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Database connection failed",
        )


# ==================================================
# ALERT RECIPIENT RESOLUTION HELPERS
# ==================================================

def get_active_alert_recipients() -> list[dict]:
    """Returns all active Guardian, Parent, and Principal recipients."""
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT id, name, email, role, phone, active
                    FROM alert_recipients
                    WHERE active = 1
                    ORDER BY id ASC
                """)
            ).mappings().all()
            return [dict(r) for r in rows]
    except Exception as e:
        print("[RECIPIENTS QUERY WARN]", e)
        return []


def resolve_notification_targets(explicit_recipient: Optional[str] = None) -> tuple[str, list[dict]]:
    """
    Resolves primary target and all registered Guardian/Parent/Principal recipients.
    Admin sends mails; registered Guardians, Parents, and Principals receive them.
    """
    active_recipients = get_active_alert_recipients()
    clean_explicit = (explicit_recipient or "").strip()

    if active_recipients:
        primary = clean_explicit or active_recipients[0]["email"]
        return primary, active_recipients

    fallback = clean_explicit or current_active_user.get("email") or os.getenv("SMTP_USER", "").strip()
    return fallback, []


# ==================================================
# AUTO-ESCALATION HELPER FOR UNREVIEWED EVENTS (<65%)
# ==================================================

def check_and_auto_escalate(background_tasks: BackgroundTasks):
    """
    Checks for pending events < 65% confidence that have remained
    unreviewed for >= 15 minutes. Automatically resolves and dispatches
    the safety report to registered Guardians, Parents, and Principals.
    """
    recipient, recipients_list = resolve_notification_targets()
    if not recipient and not recipients_list:
        return

    try:
        cutoff_dt = datetime.now(timezone.utc) - timedelta(minutes=AUTO_ESCALATION_MINUTES)
        with engine.begin() as conn:
            # Find eligible events older than 15 minutes
            if engine.dialect.name == "sqlite":
                cutoff_str = cutoff_dt.strftime("%Y-%m-%d %H:%M:%S")
                stmt = text("""
                    SELECT id, event_type, camera_id, confidence, event_timestamp
                    FROM safety_events
                    WHERE review_status = 'pending_review'
                      AND confidence < 0.65
                      AND event_timestamp <= :cutoff
                """)
                rows = conn.execute(stmt, {"cutoff": cutoff_str}).mappings().all()
            else:
                stmt = text("""
                    SELECT id, event_type, camera_id, confidence, event_timestamp
                    FROM safety_events
                    WHERE review_status = 'pending_review'
                      AND confidence < 0.65
                      AND event_timestamp <= (NOW() - INTERVAL '15 minutes')
                """)
                rows = conn.execute(stmt).mappings().all()

            for r in rows:
                conn.execute(
                    text("UPDATE safety_events SET review_status = 'auto_escalated_and_resolved' WHERE id = :id"),
                    {"id": r["id"]}
                )
                print(f"\x1b[33m[AUTO-ESCALATION 15-MIN TIMEOUT]\x1b[0m Auto-resolving event #{r['id']} ({r['event_type']}) and emailing recipients")
                background_tasks.add_task(
                    notify_account_holder,
                    recipient=recipient,
                    event_type=r["event_type"],
                    camera_id=r["camera_id"],
                    confidence=r["confidence"],
                    timestamp=to_iso(r["event_timestamp"]),
                    recipients_list=recipients_list,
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

    # Route alert emails from Admin to all registered Guardians/Parents/Principals
    recipient, recipients_list = resolve_notification_targets()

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

        # If >= 65% auto-resolved, dispatch notification immediately to recipients
        if is_auto_resolved and (recipient or recipients_list):
            print(f"\x1b[36m[HYBRID AUTO-RESOLVE ≥65%]\x1b[0m Auto-dispatched safety email to registered recipients")
            background_tasks.add_task(
                notify_account_holder,
                recipient=recipient,
                event_type=event.event_type,
                camera_id=event.camera_id,
                confidence=event.confidence,
                timestamp=event.timestamp.isoformat(),
                recipients_list=recipients_list,
            )

        return {
            "message": "Detection event saved to database",
            "event_id": row["id"],
            "event": {
                **event.model_dump(mode="json"),
                "review_status": review_status,
                "image_url": saved_image_url,
            },
            "review_status": review_status,
            "image_url": saved_image_url,
            "created_at": to_iso(row["created_at"]),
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

                event_data["event_timestamp"] = to_iso(row["event_timestamp"])
                event_data["created_at"] = to_iso(row["created_at"])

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
    # Send email to registered Guardians/Parents/Principals (plus explicit recipient if provided)
    target_recipient, recipients_list = resolve_notification_targets(recipient)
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
        event_data["event_timestamp"] = to_iso(row["event_timestamp"])
        event_data["created_at"] = to_iso(row["created_at"])

        # Send message to registered recipients upon review & resolution
        if target_recipient or recipients_list:
            background_tasks.add_task(
                notify_account_holder,
                recipient=target_recipient,
                event_type=row["event_type"],
                camera_id=row["camera_id"],
                confidence=row["confidence"],
                timestamp=to_iso(row["event_timestamp"]),
                recipients_list=recipients_list,
            )

        notified_list = list(dict.fromkeys([r["email"] for r in recipients_list] + ([target_recipient] if target_recipient else [])))
        return {
            "message": "Event marked as reviewed",
            "event": event_data,
            "notified_recipient": ", ".join(notified_list) if notified_list else target_recipient,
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
                    "attendance_date": to_iso(row["attendance_date"]),
                    "check_in": to_iso(row["check_in"]),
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
                    "attendance_date": to_iso(row["attendance_date"]),
                    "check_in": to_iso(row["check_in"]),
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
# LIST REFERENCE PHOTOS FOR A PROFILE
# ==================================================

@app.get("/children/{child_id}/photos")
def list_child_photos(child_id: str):
    clean_id = "".join(c for c in child_id.strip() if c.isalnum() or c in "_-")
    child_dir = KNOWN_FACES_DIR / clean_id
    if not child_dir.exists():
        raise HTTPException(status_code=404, detail="Child profile not found.")
    photos = []
    for p in sorted(child_dir.iterdir()):
        if p.suffix.lower() in [".jpg", ".jpeg", ".png"]:
            photos.append({"filename": p.name, "url": f"/known_faces/{clean_id}/{p.name}"})
    return {"child_id": clean_id, "photos": photos, "count": len(photos)}


# ==================================================
# DELETE A SINGLE REFERENCE PHOTO
# ==================================================

@app.delete("/children/{child_id}/photos/{filename}")
def delete_child_photo(child_id: str, filename: str):
    clean_id = "".join(c for c in child_id.strip() if c.isalnum() or c in "_-")
    # Only allow safe filenames
    safe_name = Path(filename).name
    if not safe_name or ".." in safe_name:
        raise HTTPException(status_code=400, detail="Invalid filename.")
    photo_path = KNOWN_FACES_DIR / clean_id / safe_name
    if not photo_path.exists():
        raise HTTPException(status_code=404, detail="Photo not found.")
    photo_path.unlink()
    remaining = len([p for p in (KNOWN_FACES_DIR / clean_id).glob("*") if p.suffix.lower() in [".jpg", ".jpeg", ".png"]])
    return {"status": "success", "message": f"Photo {safe_name} deleted.", "remaining_photos": remaining}


# ==================================================
# RENAME A CHILD PROFILE
# ==================================================

class RenameChildRequest(BaseModel):
    new_id: str = Field(min_length=2, max_length=50)

@app.patch("/children/{child_id}/rename")
def rename_child(child_id: str, req: RenameChildRequest):
    clean_old = "".join(c for c in child_id.strip() if c.isalnum() or c in "_-")
    clean_new = "".join(c for c in req.new_id.strip() if c.isalnum() or c in "_-")
    if not clean_old or not clean_new:
        raise HTTPException(status_code=400, detail="Invalid child ID.")
    if clean_old == clean_new:
        raise HTTPException(status_code=400, detail="New name is the same as current name.")
    old_dir = KNOWN_FACES_DIR / clean_old
    new_dir = KNOWN_FACES_DIR / clean_new
    if not old_dir.exists():
        raise HTTPException(status_code=404, detail="Child profile not found.")
    if new_dir.exists():
        raise HTTPException(status_code=409, detail=f"A profile named '{clean_new}' already exists.")
    old_dir.rename(new_dir)
    # Update attendance records
    try:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE child_attendance SET child_id = :new_id WHERE child_id = :old_id"),
                {"new_id": clean_new, "old_id": clean_old}
            )
    except Exception as e:
        print(f"[WARN] Could not update attendance records for rename: {e}")
    return {"status": "success", "old_id": clean_old, "new_id": clean_new, "message": f"Profile renamed to {clean_new}."}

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
        init_db()
    except Exception as e:
        print("[DB WARN] Could not init users table:", e)

init_users_table()

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()

@app.post("/auth/register")
def register_user(req: AuthRegisterRequest):
    pwd_hash = hash_password(req.password)
    clean_email = req.email.strip().lower()
    clean_name = req.full_name.strip()
    clean_role = req.role
    receives_alerts = 0 if clean_role == "admin" else 1

    try:
        with engine.begin() as conn:
            existing = conn.execute(
                text("SELECT id FROM users WHERE email = :email"),
                {"email": clean_email},
            ).first()
            if existing:
                raise HTTPException(status_code=400, detail="An account with this email already exists.")

            conn.execute(
                text("""
                    INSERT INTO users (email, password_hash, phone, full_name, role, receives_alerts)
                    VALUES (:email, :pwd_hash, :phone, :full_name, :role, :receives_alerts)
                """),
                {
                    "email": clean_email,
                    "pwd_hash": pwd_hash,
                    "phone": req.phone.strip(),
                    "full_name": clean_name,
                    "role": clean_role,
                    "receives_alerts": receives_alerts,
                },
            )

            # Guardians, Parents, and Principals automatically receive alert emails
            if clean_role in ("guardian", "parent", "principal"):
                existing_rec = conn.execute(
                    text("SELECT id FROM alert_recipients WHERE email = :email"),
                    {"email": clean_email},
                ).first()
                if existing_rec:
                    conn.execute(
                        text("""
                            UPDATE alert_recipients
                            SET name = :name, role = :role, phone = :phone, active = 1
                            WHERE email = :email
                        """),
                        {"name": clean_name, "role": clean_role, "phone": req.phone.strip(), "email": clean_email},
                    )
                else:
                    conn.execute(
                        text("""
                            INSERT INTO alert_recipients (name, email, role, phone, active)
                            VALUES (:name, :email, :role, :phone, 1)
                        """),
                        {"name": clean_name, "email": clean_email, "role": clean_role, "phone": req.phone.strip()},
                    )

        # Only reset session logs when an Admin creates a fresh command account
        data_reset = False
        if clean_role == "admin":
            try:
                with engine.begin() as reset_conn:
                    reset_conn.execute(text("DELETE FROM safety_events;"))
                    reset_conn.execute(text("DELETE FROM child_attendance;"))
                recent_notification_logs.clear()
                data_reset = True
            except Exception as err:
                print("[WARN] Session reset error on register:", err)

        current_active_user["email"] = clean_email
        current_active_user["role"] = clean_role
        current_active_user["full_name"] = clean_name
        current_active_user["last_active"] = datetime.now(timezone.utc)
        print(f"\x1b[32m[REGISTER SUCCESS]\x1b[0m {clean_role.upper()} logged in as: {clean_email}")

        return {
            "status": "success",
            "message": f"{clean_role.capitalize()} account created successfully.",
            "email": clean_email,
            "role": clean_role,
            "full_name": clean_name,
            "receives_alerts": bool(receives_alerts),
            "data_reset": data_reset,
        }
    except HTTPException:
        raise
    except SQLAlchemyError as err:
        raise HTTPException(status_code=500, detail=f"Database error during registration: {err}")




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
                text("SELECT id, email, password_hash, role, full_name FROM users WHERE email = :email"),
                {"email": req.email.strip().lower()}
            ).mappings().first()

            if not user or user["password_hash"] != pwd_hash:
                raise HTTPException(status_code=401, detail="Invalid email or password.")

        user_role = (user.get("role") or "admin").lower()
        user_name = user.get("full_name") or ""

        # Preserve incident history when Guardian/Parent/Principal logs in to review alerts
        data_reset = False
        if user_role == "admin":
            try:
                with engine.begin() as reset_conn:
                    reset_conn.execute(text("DELETE FROM safety_events;"))
                    reset_conn.execute(text("DELETE FROM child_attendance;"))
                recent_notification_logs.clear()
                data_reset = True
                print(f"[SESSION RESET] Fresh Admin session initialized for {user['email']}.")
            except Exception as err:
                print("[WARN] Session reset error on login:", err)

        current_active_user["email"] = user["email"]
        current_active_user["role"] = user_role
        current_active_user["full_name"] = user_name
        current_active_user["last_active"] = datetime.now(timezone.utc)
        print(f"[ACTIVE USER] Logged in: {user['email']} ({user_role.upper()})")

        return {
            "status": "success",
            "message": f"Login successful ({user_role.capitalize()}).",
            "email": user["email"],
            "role": user_role,
            "full_name": user_name,
            "data_reset": data_reset,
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
    """Syncs the currently logged-in account holder and role from the frontend."""
    clean_email = req.email.strip().lower()
    current_active_user["email"] = clean_email
    if req.role:
        current_active_user["role"] = req.role.strip().lower()
    if req.full_name is not None:
        current_active_user["full_name"] = req.full_name.strip()
    current_active_user["last_active"] = datetime.now(timezone.utc)
    print(f"\x1b[32m[SESSION SYNCED]\x1b[0m Active user: {clean_email} ({current_active_user.get('role')})")
    return {"status": "success", "active_user": clean_email, "role": current_active_user.get("role")}


@app.post("/auth/logout")
def logout_user():
    """Clears the active session on logout."""
    cleared = current_active_user.get("email")
    current_active_user["email"] = None
    current_active_user["role"] = "admin"
    current_active_user["full_name"] = None
    current_active_user["last_active"] = None
    print(f"\x1b[33m[LOGOUT]\x1b[0m Logged out user: {cleared}.")
    return {"status": "success", "message": "User logged out."}


# ==================================================
# ALERT RECIPIENT MANAGEMENT (GUARDIAN, PARENT, PRINCIPAL)
# ==================================================

@app.get("/recipients")
def list_recipients():
    """Lists registered Guardian, Parent, and Principal mail recipients + Admin sender."""
    smtp_sender = os.getenv("SMTP_USER", "").strip()
    sender_email = smtp_sender
    try:
        with engine.connect() as conn:
            admin_row = conn.execute(
                text("SELECT email, full_name FROM users WHERE role = 'admin' ORDER BY id ASC LIMIT 1")
            ).mappings().first()
            if admin_row:
                admin_name = (admin_row["full_name"] or "").strip()
                sender_email = f"{admin_name} ({admin_row['email']})" if admin_name else admin_row["email"]

            rows = conn.execute(
                text("""
                    SELECT id, name, email, role, phone, active, created_at
                    FROM alert_recipients
                    ORDER BY id DESC
                """)
            ).mappings().all()
            recipients = [
                {
                    "id": r["id"],
                    "name": r["name"] or "",
                    "email": r["email"],
                    "role": r["role"],
                    "phone": r["phone"] or "",
                    "active": bool(r["active"]),
                    "created_at": to_iso(r["created_at"]),
                }
                for r in rows
            ]
        return {
            "sender_email": sender_email,
            "smtp_relay": smtp_sender,
            "count": len(recipients),
            "recipients": recipients,
        }
    except SQLAlchemyError as err:
        raise HTTPException(status_code=500, detail=f"Could not load recipients: {err}")


@app.post("/recipients")
def add_recipient(req: RecipientCreateRequest):
    """Registers or updates a Guardian, Parent, or Principal alert recipient."""
    clean_email = req.email.strip().lower()
    if "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Please provide a valid email address.")
    try:
        with engine.begin() as conn:
            existing = conn.execute(
                text("SELECT id FROM alert_recipients WHERE email = :email"),
                {"email": clean_email},
            ).first()
            if existing:
                conn.execute(
                    text("""
                        UPDATE alert_recipients
                        SET name = :name, role = :role, phone = :phone, active = 1
                        WHERE email = :email
                    """),
                    {
                        "name": req.name.strip(),
                        "role": req.role,
                        "phone": req.phone.strip(),
                        "email": clean_email,
                    },
                )
                return {"status": "success", "message": f"Updated {req.role} recipient {clean_email}."}

            row = conn.execute(
                text("""
                    INSERT INTO alert_recipients (name, email, role, phone, active)
                    VALUES (:name, :email, :role, :phone, 1)
                    RETURNING id
                """),
                {
                    "name": req.name.strip(),
                    "email": clean_email,
                    "role": req.role,
                    "phone": req.phone.strip(),
                },
            ).mappings().one()
        return {
            "status": "success",
            "id": row["id"],
            "message": f"Registered {req.role} ({clean_email}) to receive safety alert mails.",
        }
    except SQLAlchemyError as err:
        raise HTTPException(status_code=500, detail=f"Could not save recipient: {err}")


@app.patch("/recipients/{recipient_id}/toggle")
def toggle_recipient(recipient_id: int):
    """Enables or pauses mail alerts for a registered recipient."""
    try:
        with engine.begin() as conn:
            row = conn.execute(
                text("SELECT id, active FROM alert_recipients WHERE id = :id"),
                {"id": recipient_id},
            ).mappings().first()
            if not row:
                raise HTTPException(status_code=404, detail="Recipient not found.")
            new_active = 0 if row["active"] else 1
            conn.execute(
                text("UPDATE alert_recipients SET active = :active WHERE id = :id"),
                {"active": new_active, "id": recipient_id},
            )
        return {"status": "success", "id": recipient_id, "active": bool(new_active)}
    except HTTPException:
        raise
    except SQLAlchemyError as err:
        raise HTTPException(status_code=500, detail=f"Could not update recipient: {err}")


@app.delete("/recipients/{recipient_id}")
def delete_recipient(recipient_id: int):
    """Removes a recipient from the mail alert list."""
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("DELETE FROM alert_recipients WHERE id = :id RETURNING id"),
                {"id": recipient_id},
            ).first()
            if not res:
                raise HTTPException(status_code=404, detail="Recipient not found.")
        return {"status": "success", "deleted_id": recipient_id}
    except HTTPException:
        raise
    except SQLAlchemyError as err:
        raise HTTPException(status_code=500, detail=f"Could not delete recipient: {err}")


@app.post("/camera/location")
def update_location(req: LocationUpdateRequest):
    """Updates device GPS coordinates and street address from the browser."""
    geo = update_client_gps(req.latitude, req.longitude, req.location_name)
    return {"status": "success", "geo": geo}


@app.get("/camera/location")
def get_location():
    """Retrieves current resolved location and Google Maps URL."""
    return {"status": "success", "geo": resolve_current_geo()}


# ==================================================
# UPLOADED VIDEO VIOLENCE / ABNORMAL ACTIVITY ANALYSIS
# ==================================================

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".wmv", ".flv", ".m4v"}
MAX_VIDEO_UPLOAD_BYTES = 200 * 1024 * 1024  # 200 MB


def _parse_video_upload(
    body: bytes,
    content_type: str,
    query_filename: Optional[str],
    query_recipient: Optional[str],
    query_camera_id: Optional[str],
    query_threshold: Optional[float],
) -> tuple[bytes, str, Optional[str], str, float]:
    """Parses multipart/form-data or raw video binary uploads without python-multipart."""
    if not body:
        raise HTTPException(status_code=400, detail="Uploaded video payload is empty.")
    if len(body) > MAX_VIDEO_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Video exceeds 200 MB size limit.")

    filename = query_filename or "uploaded_video.mp4"
    recipient = query_recipient
    camera_id = query_camera_id or "video_upload"
    threshold = query_threshold if query_threshold is not None else DEFAULT_THRESHOLD
    video_bytes = body

    if "multipart/form-data" in content_type.lower():
        environ = {
            "REQUEST_METHOD": "POST",
            "CONTENT_TYPE": content_type,
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": BytesIO(body),
        }
        _, form, files = parse_form_data(environ)
        file_storage = files.get("file") or next(iter(files.values()), None)
        if file_storage is None:
            raise HTTPException(status_code=400, detail="No video file field ('file') found in upload.")
        video_bytes = file_storage.read()
        if not video_bytes:
            raise HTTPException(status_code=400, detail="Uploaded video file is empty.")
        if file_storage.filename:
            filename = Path(file_storage.filename).name
        if form.get("recipient"):
            recipient = form.get("recipient").strip()
        if form.get("camera_id"):
            camera_id = form.get("camera_id").strip() or camera_id
        if form.get("threshold"):
            try:
                threshold = float(form.get("threshold"))
            except ValueError:
                pass

    safe_name = Path(filename).name or "uploaded_video.mp4"
    ext = Path(safe_name).suffix.lower() or ".mp4"
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported video format '{ext}'. Supported formats: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}",
        )

    threshold = max(0.30, min(0.95, float(threshold)))
    camera_id = camera_id[:50] or "video_upload"
    return video_bytes, safe_name, recipient, camera_id, threshold


@app.post("/videos/analyze")
async def analyze_uploaded_video(
    request: Request,
    filename: Optional[str] = Query(default=None),
    recipient: Optional[str] = Query(default=None),
    camera_id: Optional[str] = Query(default=None),
    threshold: Optional[float] = Query(default=None, ge=0.30, le=0.95),
):
    """
    Uploads a video (e.g., abnormal activity / children fighting clip), runs
    ResNet18 + LSTM violence detection across sliding windows, logs any detected
    violence event to the database, and immediately dispatches an alert email.
    """
    body = await request.body()
    content_type = request.headers.get("content-type", "")
    header_filename = request.headers.get("x-filename")

    video_bytes, safe_name, form_recipient, resolved_cam_id, resolved_threshold = _parse_video_upload(
        body=body,
        content_type=content_type,
        query_filename=filename or header_filename,
        query_recipient=recipient,
        query_camera_id=camera_id,
        query_threshold=threshold,
    )

    ext = Path(safe_name).suffix.lower() or ".mp4"
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(video_bytes)
            tmp_path = Path(tmp.name)

        # Release uploaded request buffers before running PyTorch inference
        del body, video_bytes

        analysis = await run_in_threadpool(
            analyze_video_file,
            video_path=tmp_path,
            snapshots_dir=SNAPSHOTS_DIR,
            threshold=resolved_threshold,
            original_filename=safe_name,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except FileNotFoundError as fnf:
        raise HTTPException(status_code=500, detail=str(fnf))
    except Exception as exc:
        print(f"[VIDEO ANALYZE ERROR] {type(exc).__name__}: {exc}")
        raise HTTPException(status_code=500, detail=f"Video analysis error: {exc}")
    finally:
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass

    violence_detected = bool(analysis["violence_detected"])
    peak_conf = float(analysis["peak_confidence"])
    now_dt = datetime.now(timezone.utc)
    event_id = None
    review_status = None
    email_sent = False
    email_recipient = None
    email_status = "not_triggered"

    if violence_detected:
        review_status = "auto_reviewed" if peak_conf >= AUTO_RESOLVE_HIGH_CONFIDENCE else "pending_review"
        try:
            with engine.begin() as connection:
                row = connection.execute(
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
                        RETURNING id
                    """),
                    {
                        "event_type": "violence_detected",
                        "camera_id": resolved_cam_id,
                        "confidence": peak_conf,
                        "event_timestamp": now_dt,
                        "review_status": review_status,
                        "image_url": analysis.get("snapshot_url"),
                    },
                ).mappings().one()
                event_id = row["id"]
        except SQLAlchemyError as err:
            print("[DB ERROR in analyze_uploaded_video]", err)

        target_recipient, recipients_list = resolve_notification_targets(form_recipient)
        if target_recipient or recipients_list:
            notified_emails = list(
                dict.fromkeys(
                    [r["email"] for r in recipients_list]
                    + ([target_recipient] if target_recipient else [])
                )
            )
            email_recipient = ", ".join(notified_emails)
            peak_win = analysis.get("peak_window") or {}
            email_details = {
                "source_type": "uploaded_video",
                "filename": safe_name,
                "peak_start_sec": peak_win.get("start_time_sec", 0.0),
                "peak_end_sec": peak_win.get("end_time_sec", 0.0),
                "violent_windows_count": analysis.get("violent_windows_count", 1),
                "windows_analyzed": analysis.get("windows_analyzed", 1),
                "duration_seconds": analysis.get("duration_seconds", 0.0),
            }
            email_sent = await run_in_threadpool(
                notify_account_holder,
                recipient=target_recipient,
                event_type="violence_detected",
                camera_id=resolved_cam_id,
                confidence=peak_conf,
                timestamp=now_dt.isoformat(),
                details=email_details,
                attachment_path=analysis.get("snapshot_path"),
                recipients_list=recipients_list,
            )
            latest_log = recent_notification_logs[0] if recent_notification_logs else {}
            email_status = latest_log.get("status", "Delivered" if email_sent else "Failed")
        else:
            email_status = "no_recipient_configured"

    # Omit internal filesystem path from API response
    public_analysis = {k: v for k, v in analysis.items() if k != "snapshot_path"}

    return {
        "status": "success",
        **public_analysis,
        "camera_id": resolved_cam_id,
        "event_id": event_id,
        "review_status": review_status,
        "email_sent": email_sent,
        "email_recipient": email_recipient,
        "email_status": email_status,
        "analyzed_at": now_dt.isoformat(),
    }
