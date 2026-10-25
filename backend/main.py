
from datetime import datetime, timezone
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from database import engine


# ==================================================
# APPLICATION
# ==================================================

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


# ==================================================
# DATA MODELS
# ==================================================

class DetectionEvent(BaseModel):
    event_type: Literal[
        "person_detected",
        "unknown_person",
        "fire_detected",
        "smoke_detected",
    ]
    camera_id: str = Field(min_length=1, max_length=50)
    confidence: float = Field(ge=0, le=1)
    timestamp: datetime
    review_status: Literal["pending_review"] = "pending_review"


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
# SAVE DETECTION EVENT
# ==================================================

@app.post("/events")
def create_event(event: DetectionEvent):
    try:
        with engine.begin() as connection:
            result = connection.execute(
                text("""
                    INSERT INTO safety_events (
                        event_type,
                        camera_id,
                        confidence,
                        event_timestamp,
                        review_status
                    )
                    VALUES (
                        :event_type,
                        :camera_id,
                        :confidence,
                        :event_timestamp,
                        :review_status
                    )
                    RETURNING id, created_at
                """),
                {
                    "event_type": event.event_type,
                    "camera_id": event.camera_id,
                    "confidence": event.confidence,
                    "event_timestamp": event.timestamp,
                    "review_status": event.review_status,
                },
            )

            row = result.mappings().one()

        return {
            "message": "Detection event saved to PostgreSQL",
            "event_id": row["id"],
            "event": event.model_dump(mode="json"),
            "created_at": row["created_at"].isoformat(),
        }

    except SQLAlchemyError:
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
):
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
                        created_at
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
def review_event(event_id: int):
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
                        created_at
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

        return {
            "message": "Event marked as reviewed",
            "event": event_data,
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
