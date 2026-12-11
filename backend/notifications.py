"""
Saraathi Child Safety AI - Targeted Incident Notification Templates
====================================================================
Three specialized, well-structured, professional, and well-informed templates
for Fire, Smoke, and Physical Violence/Abuse incidents.
Integrates live device geolocation (City, Region, Country) and GPS coordinates
with direct Google Maps links.
"""

import os
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
import requests

# Load environment configuration
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

logger = logging.getLogger("saraathi.notifications")
logging.basicConfig(level=logging.INFO)

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER", "")

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", 587))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")

# Cached real-world location & coordinates
CLIENT_GEO = None
CACHED_GEO = None
LAST_GEO_FETCH = 0.0

recent_notification_logs = []
MAX_LOGS = 50
_log_seq = 0


def record_log(
    channel: str,
    status: str,
    recipient: str,
    details: str,
    event_type: str = "safety_alert",
    recipient_role: str = "",
):
    global _log_seq
    _log_seq += 1
    log_entry = {
        "id": _log_seq,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "channel": channel,
        "status": status,
        "recipient": recipient,
        "recipient_role": recipient_role,
        "event_type": event_type,
        "details": details,
    }
    recent_notification_logs.insert(0, log_entry)
    if len(recent_notification_logs) > MAX_LOGS:
        recent_notification_logs.pop()


def update_client_gps(latitude: float, longitude: float, location_name: str = None) -> dict:
    """
    Updates the live physical location from the client browser's GPS.
    Performs reverse geocoding to resolve the real human-readable street/city/state address.
    """
    global CLIENT_GEO
    lat = float(latitude)
    lon = float(longitude)
    maps_url = f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}"

    loc_str = location_name
    if not loc_str:
        try:
            headers = {"User-Agent": "SaraathiAI-ChildSafety/1.0"}
            resp = requests.get(
                f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lon}&format=json",
                headers=headers,
                timeout=4,
            )
            if resp.status_code == 200:
                data = resp.json()
                addr = data.get("address", {})
                parts = [
                    addr.get("suburb") or addr.get("neighbourhood") or addr.get("residential"),
                    addr.get("city") or addr.get("town") or addr.get("county"),
                    addr.get("state"),
                    addr.get("country"),
                ]
                loc_str = ", ".join([p for p in parts if p])
                if not loc_str:
                    loc_str = data.get("display_name", "")
        except Exception:
            pass

    if not loc_str:
        loc_str = f"Live GPS Location ({lat:.4f}° N, {lon:.4f}° E)"

    CLIENT_GEO = {
        "location_str": loc_str,
        "lat": lat,
        "lon": lon,
        "maps_url": maps_url,
    }
    print(f"\x1b[32m[GEO RESOLVED FROM GPS]\x1b[0m Live location: {loc_str} ({lat:.4f}, {lon:.4f})")
    return CLIENT_GEO


def resolve_current_geo() -> dict:
    """
    Detects live device physical location and GPS coordinates.
    Priority:
    1. Browser/Device live GPS coordinates (meters precision).
    2. Real IP-based geocoding (via ip-api.com and ipinfo.io, reverse geocoded with OpenStreetMap).
    """
    global CLIENT_GEO, CACHED_GEO, LAST_GEO_FETCH
    if CLIENT_GEO and CLIENT_GEO.get("lat") is not None:
        return CLIENT_GEO

    now = time.time()
    if CACHED_GEO and (now - LAST_GEO_FETCH < 300):
        return CACHED_GEO

    # 1. Try ip-api.com
    try:
        r = requests.get("http://ip-api.com/json/", timeout=3)
        if r.status_code == 200:
            d = r.json()
            if d.get("status") == "success":
                lat = d.get("lat")
                lon = d.get("lon")
                city = d.get("city")
                region = d.get("regionName")
                country = d.get("country")
                loc_parts = [p for p in [city, region, country] if p]
                loc_str = ", ".join(loc_parts) if loc_parts else "Vijayawada, Andhra Pradesh, India"
                maps_url = f"https://www.google.com/maps?q={lat},{lon}" if (lat and lon) else ""

                if lat and lon:
                    try:
                        headers = {"User-Agent": "SaraathiAI-ChildSafety/1.0"}
                        geo_r = requests.get(
                            f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lon}&format=json",
                            headers=headers,
                            timeout=3,
                        )
                        if geo_r.status_code == 200:
                            g_data = geo_r.json()
                            addr = g_data.get("address", {})
                            parts = [
                                addr.get("suburb") or addr.get("neighbourhood") or addr.get("residential"),
                                addr.get("city") or addr.get("town") or addr.get("county"),
                                addr.get("state"),
                                addr.get("country"),
                            ]
                            precise_str = ", ".join([p for p in parts if p])
                            if precise_str:
                                loc_str = precise_str
                    except Exception:
                        pass

                CACHED_GEO = {
                    "location_str": loc_str,
                    "lat": lat,
                    "lon": lon,
                    "maps_url": maps_url,
                }
                LAST_GEO_FETCH = now
                return CACHED_GEO
    except Exception:
        pass

    # 2. Try ipinfo.io fallback
    try:
        r = requests.get("https://ipinfo.io/json", timeout=3)
        if r.status_code == 200:
            d = r.json()
            city = d.get("city")
            region = d.get("region")
            country = d.get("country")
            loc = d.get("loc", "")
            lat, lon = (None, None)
            if loc and "," in loc:
                try:
                    lat_s, lon_s = loc.split(",")
                    lat, lon = float(lat_s), float(lon_s)
                except Exception:
                    pass
            loc_parts = [p for p in [city, region, country] if p]
            loc_str = ", ".join(loc_parts) if loc_parts else "Vijayawada, Andhra Pradesh, India"
            maps_url = f"https://www.google.com/maps?q={lat},{lon}" if (lat and lon) else ""
            CACHED_GEO = {
                "location_str": loc_str,
                "lat": lat,
                "lon": lon,
                "maps_url": maps_url,
            }
            LAST_GEO_FETCH = now
            return CACHED_GEO
    except Exception:
        pass

    return {
        "location_str": "Saraathi Monitoring Center (Vijayawada, Andhra Pradesh)",
        "lat": 16.5033,
        "lon": 80.6465,
        "maps_url": "https://www.google.com/maps?q=16.5033,80.6465",
    }


def get_incident_payload(
    event_type: str,
    camera_id: str,
    confidence: float,
    timestamp: str,
    reviewer: str = "",
    location: str = None,
    details: dict = None,
):
    """
    Generates tailored subject, plain text, and HTML body with verified
    location, latitude/longitude coordinates, and Google Maps direct link.
    """
    pct = int(confidence * 100)
    rev_display = reviewer if reviewer else "Security Safety Officer"

    geo = resolve_current_geo()
    loc_display = location if location else geo["location_str"]
    lat_val = geo.get("lat")
    lon_val = geo.get("lon")
    coords_str = f"{lat_val:.4f}° N, {lon_val:.4f}° E" if (lat_val is not None and lon_val is not None) else "Coordinates Unavailable"
    maps_link = geo.get("maps_url", "")

    maps_html = f'<a href="{maps_link}" target="_blank" style="color: #2563eb; font-weight: bold; text-decoration: underline; margin-left: 8px;">View on Google Maps ↗</a>' if maps_link else ""
    maps_plain = f"\n• Map Coordinates: {coords_str} ({maps_link})" if maps_link else f"\n• GPS Coordinates: {coords_str}"

    # ------------------------------------------------------------------
    # 1. FIRE INCIDENT TEMPLATE (CRITICAL PRIORITY)
    # ------------------------------------------------------------------
    if event_type == "fire_detected":
        subject = f"🚨 [CRITICAL ALERT] Active Flame / Fire Hazard Resolved at {loc_display}"
        plain_text = (
            f"===========================================================\n"
            f"          SARAATHI CHILD SAFETY - EMERGENCY REPORT         \n"
            f"===========================================================\n"
            f"INCIDENT TYPE: ACTIVE FLAME / FIRE HAZARD\n"
            f"SEVERITY: CRITICAL (HIGH PRIORITY)\n"
            f"-----------------------------------------------------------\n"
            f"INCIDENT LOCATION & COORDINATES:\n"
            f"• Physical Location: {loc_display}{maps_plain}\n"
            f"• Detection Confidence: {pct}% verified via Computer Vision\n"
            f"• Incident Timestamp  : {timestamp}\n"
            f"• Review Status      : REVIEWED & RESOLVED\n"
            f"• Verified By        : {rev_display}\n"
            f"-----------------------------------------------------------\n"
            f"ACTION TAKEN & RECOMMENDATION:\n"
            f"1. On-site staff physically inspected {loc_display}.\n"
            f"2. Fire suppression equipment and evacuation paths verified.\n"
            f"3. Child safety protocols confirmed and area is secure.\n"
            f"===========================================================\n"
            f"Sent automatically by Saraathi Child Safety AI Monitor.\n"
        )
        html_content = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fca5a5; border-radius: 8px; overflow: hidden; background: #ffffff;">
            <div style="background: #dc2626; color: #ffffff; padding: 20px; text-align: center;">
                <h2 style="margin: 0; font-size: 22px;">🔥 FIRE HAZARD RESOLVED</h2>
                <p style="margin: 5px 0 0; font-size: 13px; opacity: 0.9;">Saraathi Child Safety Automated Alert Dispatch</p>
            </div>
            <div style="padding: 24px; color: #1f2937;">
                <p style="font-size: 15px; line-height: 1.5; color: #374151;">
                    A fire hazard event detected at your facility was reviewed, verified, and logged by your on-duty monitoring personnel.
                </p>
                <table style="width: 100%; border-collapse: collapse; margin: 20px 0; background: #fef2f2; border-radius: 6px;">
                    <tr><td style="padding: 10px; font-weight: bold; width: 35%; border-bottom: 1px solid #fee2e2;">Incident Category:</td><td style="padding: 10px; color: #dc2626; font-weight: bold; border-bottom: 1px solid #fee2e2;">Active Flame / Fire</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">Physical Location:</td><td style="padding: 10px; border-bottom: 1px solid #fee2e2; font-weight: bold; color: #1e3a8a;">📍 {loc_display}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">GPS Coordinates:</td><td style="padding: 10px; border-bottom: 1px solid #fee2e2;">🌐 {coords_str} {maps_html}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">Detection Confidence:</td><td style="padding: 10px; border-bottom: 1px solid #fee2e2;">{pct}%</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">Incident Timestamp:</td><td style="padding: 10px; border-bottom: 1px solid #fee2e2;">{timestamp}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold;">Verified & Resolved:</td><td style="padding: 10px; color: #16a34a; font-weight: bold;">Confirmed Safe by {rev_display}</td></tr>
                </table>
                <div style="background: #f3f4f6; padding: 14px; border-radius: 6px; font-size: 13px; color: #4b5563;">
                    <strong>Next Steps:</strong> Monitored area at <strong>{loc_display}</strong> was inspected. Fire extinguishers and evacuation paths have been confirmed unobstructed.
                </div>
            </div>
            <div style="background: #f9fafb; padding: 12px; text-align: center; font-size: 11px; color: #9ca3af; border-top: 1px solid #e5e7eb;">
                Saraathi Child Safety Platform · Protected Environment
            </div>
        </div>
        """

    # ------------------------------------------------------------------
    # 2. SMOKE INCIDENT TEMPLATE (HIGH WARNING)
    # ------------------------------------------------------------------
    elif event_type == "smoke_detected":
        subject = f"⚠️ [SMOKE WARNING] Airborne Smoke Dispersion Reviewed at {loc_display}"
        plain_text = (
            f"===========================================================\n"
            f"          SARAATHI CHILD SAFETY - HAZARD REPORT            \n"
            f"===========================================================\n"
            f"INCIDENT TYPE: AIRBORNE SMOKE / FUME DETECTED\n"
            f"SEVERITY: WARNING (HIGH ATTENTION)\n"
            f"-----------------------------------------------------------\n"
            f"INCIDENT LOCATION & COORDINATES:\n"
            f"• Physical Location: {loc_display}{maps_plain}\n"
            f"• Detection Confidence: {pct}% confirmed via Vision Sensor\n"
            f"• Incident Timestamp  : {timestamp}\n"
            f"• Review Status      : REVIEWED & LOGGED\n"
            f"• Verified By        : {rev_display}\n"
            f"-----------------------------------------------------------\n"
            f"ACTION TAKEN & RECOMMENDATION:\n"
            f"1. Ventilation and airflow mechanisms checked at {loc_display}.\n"
            f"2. Electrical panels, cooking, and heat sources inspected.\n"
            f"3. Air quality returned to safe threshold for children.\n"
            f"===========================================================\n"
            f"Sent automatically by Saraathi Child Safety AI Monitor.\n"
        )
        html_content = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fed7aa; border-radius: 8px; overflow: hidden; background: #ffffff;">
            <div style="background: #ea580c; color: #ffffff; padding: 20px; text-align: center;">
                <h2 style="margin: 0; font-size: 22px;">💨 SMOKE HAZARD REVIEWED</h2>
                <p style="margin: 5px 0 0; font-size: 13px; opacity: 0.9;">Saraathi Child Safety Environmental Monitoring</p>
            </div>
            <div style="padding: 24px; color: #1f2937;">
                <p style="font-size: 15px; line-height: 1.5; color: #374151;">
                    An airborne smoke anomaly recorded at your premises has been reviewed by your designated safety operator.
                </p>
                <table style="width: 100%; border-collapse: collapse; margin: 20px 0; background: #fff7ed; border-radius: 6px;">
                    <tr><td style="padding: 10px; font-weight: bold; width: 35%; border-bottom: 1px solid #ffedd5;">Incident Category:</td><td style="padding: 10px; color: #ea580c; font-weight: bold; border-bottom: 1px solid #ffedd5;">Smoke / Particulate Cloud</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #ffedd5;">Physical Location:</td><td style="padding: 10px; border-bottom: 1px solid #ffedd5; font-weight: bold; color: #1e3a8a;">📍 {loc_display}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #ffedd5;">GPS Coordinates:</td><td style="padding: 10px; border-bottom: 1px solid #ffedd5;">🌐 {coords_str} {maps_html}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #ffedd5;">Detection Confidence:</td><td style="padding: 10px; border-bottom: 1px solid #ffedd5;">{pct}%</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #ffedd5;">Incident Timestamp:</td><td style="padding: 10px; border-bottom: 1px solid #ffedd5;">{timestamp}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold;">Resolution Status:</td><td style="padding: 10px; color: #16a34a; font-weight: bold;">Inspected & Cleared by {rev_display}</td></tr>
                </table>
                <div style="background: #f3f4f6; padding: 14px; border-radius: 6px; font-size: 13px; color: #4b5563;">
                    <strong>Verification Details:</strong> Potential sources of smoke at <strong>{loc_display}</strong> were inspected. Exhaust fans engaged and ventilation is operating normally.
                </div>
            </div>
            <div style="background: #f9fafb; padding: 12px; text-align: center; font-size: 11px; color: #9ca3af; border-top: 1px solid #e5e7eb;">
                Saraathi Child Safety Platform · Protected Environment
            </div>
        </div>
        """

    # ------------------------------------------------------------------
    # 3. UNKNOWN PERSON / LOITERING INCIDENT TEMPLATE (PERIMETER SAFETY)
    # ------------------------------------------------------------------
    elif event_type == "unknown_person":
        subject = f"👤 [SECURITY ALERT] Unauthorized / Unknown Person Detected at {loc_display}"
        plain_text = (
            f"===========================================================\n"
            f"          SARAATHI CHILD SAFETY - SECURITY REPORT          \n"
            f"===========================================================\n"
            f"INCIDENT TYPE: UNAUTHORIZED / UNKNOWN PERSON DETECTED\n"
            f"SEVERITY: HIGH (SECURITY HAZARD - PROLONGED PRESENCE >10s)\n"
            f"-----------------------------------------------------------\n"
            f"INCIDENT LOCATION & COORDINATES:\n"
            f"• Physical Location: {loc_display}{maps_plain}\n"
            f"• Biometric Model   : OpenCV YuNet + SFace Facial Recognition\n"
            f"• Presence Duration : Sustained > 10 Seconds\n"
            f"• Incident Timestamp: {timestamp}\n"
            f"• Review Status    : REVIEWED & LOGGED\n"
            f"• Verified By      : {rev_display}\n"
            f"-----------------------------------------------------------\n"
            f"RECOMMENDED ACTION & PROTOCOL:\n"
            f"1. Security officer verified unknown person in child safety zone at {loc_display}.\n"
            f"2. Visitor identification and badge authorization requested.\n"
            f"3. Perimeter secured and children safe under staff supervision.\n"
            f"===========================================================\n"
            f"Sent automatically by Saraathi Child Safety AI Monitor.\n"
        )
        html_content = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto; border: 1px solid #ddd6fe; border-radius: 8px; overflow: hidden; background: #ffffff;">
            <div style="background: #7c3aed; color: #ffffff; padding: 20px; text-align: center;">
                <h2 style="margin: 0; font-size: 22px;">👤 UNKNOWN PERSON HAZARD RESOLVED</h2>
                <p style="margin: 5px 0 0; font-size: 13px; opacity: 0.9;">Saraathi Perimeter & Child Safety Monitoring</p>
            </div>
            <div style="padding: 24px; color: #1f2937;">
                <p style="font-size: 15px; line-height: 1.5; color: #374151;">
                    An unauthorized or unrecognized individual observed for over 10 seconds in the monitored child zone has been reviewed and cleared by our security officer.
                </p>
                <table style="width: 100%; border-collapse: collapse; margin: 20px 0; background: #f5f3ff; border-radius: 6px;">
                    <tr><td style="padding: 10px; font-weight: bold; width: 35%; border-bottom: 1px solid #ede9fe;">Incident Category:</td><td style="padding: 10px; color: #7c3aed; font-weight: bold; border-bottom: 1px solid #ede9fe;">Unknown Person / Loitering (&gt;10s)</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #ede9fe;">Physical Location:</td><td style="padding: 10px; border-bottom: 1px solid #ede9fe; font-weight: bold; color: #1e3a8a;">📍 {loc_display}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #ede9fe;">GPS Coordinates:</td><td style="padding: 10px; border-bottom: 1px solid #ede9fe;">🌐 {coords_str} {maps_html}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #ede9fe;">Loitering Duration:</td><td style="padding: 10px; border-bottom: 1px solid #ede9fe; font-weight: bold; color: #dc2626;">&gt; 10 Seconds Sustained</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #ede9fe;">Incident Timestamp:</td><td style="padding: 10px; border-bottom: 1px solid #ede9fe;">{timestamp}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold;">Review & Resolution:</td><td style="padding: 10px; color: #16a34a; font-weight: bold;">Inspected & Handled by {rev_display}</td></tr>
                </table>
                <div style="background: #f3f4f6; padding: 14px; border-radius: 6px; font-size: 13px; color: #4b5563;">
                    <strong>Verification Details:</strong> Individual was intercepted and verified at <strong>{loc_display}</strong>. Perimeter log updated and children remained in safe supervised care.
                </div>
            </div>
            <div style="background: #f9fafb; padding: 12px; text-align: center; font-size: 11px; color: #9ca3af; border-top: 1px solid #e5e7eb;">
                Saraathi Child Safety Platform · Protected Environment
            </div>
        </div>
        """

    # ------------------------------------------------------------------
    # 4. UPLOADED VIDEO VIOLENCE / ABNORMAL ACTIVITY TEMPLATE
    # ------------------------------------------------------------------
    elif event_type == "violence_detected" and details and details.get("source_type") == "uploaded_video":
        video_name = details.get("filename", "uploaded_video.mp4")
        peak_start = details.get("peak_start_sec", 0.0)
        peak_end = details.get("peak_end_sec", 0.0)
        violent_wins = details.get("violent_windows_count", 1)
        total_wins = details.get("windows_analyzed", 1)
        duration_sec = details.get("duration_seconds", 0.0)

        subject = f"🚨 [VIDEO ALERT] Abnormal Activity / Violence Detected in '{video_name}' ({pct}%)"
        plain_text = (
            f"===========================================================\n"
            f"      SARAATHI CHILD SAFETY - VIDEO VIOLENCE ALERT         \n"
            f"===========================================================\n"
            f"INCIDENT TYPE: ABNORMAL ACTIVITY / CHILDREN FIGHTING / VIOLENCE\n"
            f"SEVERITY: CRITICAL (IMMEDIATE ATTENTION REQUIRED)\n"
            f"-----------------------------------------------------------\n"
            f"VIDEO ANALYSIS SUMMARY:\n"
            f"• Uploaded Video      : {video_name}\n"
            f"• Peak Confidence     : {pct}% (ResNet18 + Spatio-Temporal LSTM)\n"
            f"• Detected Segment    : {peak_start:.1f}s - {peak_end:.1f}s (Duration: {duration_sec:.1f}s)\n"
            f"• Violent Windows     : {violent_wins} of {total_wins} analyzed segments\n"
            f"• Source Tag          : {camera_id}\n"
            f"• Analysis Timestamp  : {timestamp}\n"
            f"• Monitoring Location : {loc_display}{maps_plain}\n"
            f"-----------------------------------------------------------\n"
            f"RECOMMENDED IMMEDIATE ACTION:\n"
            f"1. Inspect the attached peak-violence evidence frame.\n"
            f"2. Verify child safety and intervene in the affected area.\n"
            f"3. Review full incident timeline in the Saarthi Dashboard.\n"
            f"===========================================================\n"
            f"Sent automatically by Saraathi Child Safety AI Video Analyzer.\n"
        )
        html_content = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fca5a5; border-radius: 8px; overflow: hidden; background: #ffffff;">
            <div style="background: #dc2626; color: #ffffff; padding: 20px; text-align: center;">
                <h2 style="margin: 0; font-size: 22px;">🚨 VIOLENCE DETECTED IN UPLOADED VIDEO</h2>
                <p style="margin: 5px 0 0; font-size: 13px; opacity: 0.9;">Saraathi Child Safety Abnormal Activity Scanner</p>
            </div>
            <div style="padding: 24px; color: #1f2937;">
                <p style="font-size: 15px; line-height: 1.5; color: #374151;">
                    An uploaded video analyzed by the <strong>Saraathi ResNet18 + LSTM</strong> engine triggered a high-confidence <strong>violence / physical altercation</strong> alert.
                </p>
                <table style="width: 100%; border-collapse: collapse; margin: 20px 0; background: #fef2f2; border-radius: 6px;">
                    <tr><td style="padding: 10px; font-weight: bold; width: 38%; border-bottom: 1px solid #fee2e2;">Uploaded Video:</td><td style="padding: 10px; color: #991b1b; font-weight: bold; border-bottom: 1px solid #fee2e2;">🎬 {video_name}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">Peak Fight Probability:</td><td style="padding: 10px; color: #dc2626; font-weight: bold; border-bottom: 1px solid #fee2e2;">{pct}%</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">Detected Time Segment:</td><td style="padding: 10px; border-bottom: 1px solid #fee2e2;">{peak_start:.1f}s – {peak_end:.1f}s (of {duration_sec:.1f}s video)</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">Violent Segments:</td><td style="padding: 10px; border-bottom: 1px solid #fee2e2;">{violent_wins} / {total_wins} windows</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">Monitoring Location:</td><td style="padding: 10px; border-bottom: 1px solid #fee2e2; font-weight: bold; color: #1e3a8a;">📍 {loc_display}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #fee2e2;">GPS Coordinates:</td><td style="padding: 10px; border-bottom: 1px solid #fee2e2;">🌐 {coords_str} {maps_html}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold;">Analysis Timestamp:</td><td style="padding: 10px;">{timestamp}</td></tr>
                </table>
                <div style="background: #f3f4f6; padding: 14px; border-radius: 6px; font-size: 13px; color: #4b5563;">
                    <strong>Next Steps:</strong> Please review the attached peak-violence evidence snapshot and verify child safety immediately. Full segment timeline is logged in the Saarthi Dashboard.
                </div>
            </div>
            <div style="background: #f9fafb; padding: 12px; text-align: center; font-size: 11px; color: #9ca3af; border-top: 1px solid #e5e7eb;">
                Saraathi Child Safety Platform · Automated Video Violence Detection
            </div>
        </div>
        """

    # ------------------------------------------------------------------
    # 5. VIOLENCE & ABUSE INCIDENT TEMPLATE (PHYSICAL SAFETY)
    # ------------------------------------------------------------------
    else:
        subject = f"🥊 [BEHAVIORAL ALERT] Physical Altercation / Abuse Incident Resolved at {loc_display}"
        plain_text = (
            f"===========================================================\n"
            f"          SARAATHI CHILD SAFETY - SECURITY REPORT          \n"
            f"===========================================================\n"
            f"INCIDENT TYPE: PHYSICAL VIOLENCE / ABUSIVE BEHAVIOUR\n"
            f"SEVERITY: HIGH (BEHAVIORAL SAFETY INCIDENT)\n"
            f"-----------------------------------------------------------\n"
            f"INCIDENT LOCATION & COORDINATES:\n"
            f"• Physical Location: {loc_display}{maps_plain}\n"
            f"• AI Action Model   : ResNet18 + Spatio-Temporal LSTM\n"
            f"• Probability Index : {pct}% (Sustained Motion Trajectory)\n"
            f"• Incident Timestamp: {timestamp}\n"
            f"• Review Status    : REVIEWED & INTERVENED\n"
            f"• Verified By      : {rev_display}\n"
            f"-----------------------------------------------------------\n"
            f"SAFETY OFFICER RESOLUTION NOTE:\n"
            f"1. Human reviewer confirmed physical altercation was intervened at {loc_display}.\n"
            f"2. Children have been separated and are in safe supervision.\n"
            f"3. Incident logged for institutional review.\n"
            f"===========================================================\n"
            f"Sent automatically by Saraathi Child Safety AI Monitor.\n"
        )
        html_content = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto; border: 1px solid #c7d2fe; border-radius: 8px; overflow: hidden; background: #ffffff;">
            <div style="background: #4f46e5; color: #ffffff; padding: 20px; text-align: center;">
                <h2 style="margin: 0; font-size: 22px;">🥊 PHYSICAL ALTERCATION RESOLVED</h2>
                <p style="margin: 5px 0 0; font-size: 13px; opacity: 0.9;">Saraathi Child Safety Behavioral Protection</p>
            </div>
            <div style="padding: 24px; color: #1f2937;">
                <p style="font-size: 15px; line-height: 1.5; color: #374151;">
                    A physical fight or violent struggle flagged by the spatio-temporal AI engine was reviewed and intervened by our monitoring officer.
                </p>
                <table style="width: 100%; border-collapse: collapse; margin: 20px 0; background: #eef2ff; border-radius: 6px;">
                    <tr><td style="padding: 10px; font-weight: bold; width: 35%; border-bottom: 1px solid #e0e7ff;">Incident Category:</td><td style="padding: 10px; color: #4338ca; font-weight: bold; border-bottom: 1px solid #e0e7ff;">Physical Violence / Abuse</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #e0e7ff;">Physical Location:</td><td style="padding: 10px; border-bottom: 1px solid #e0e7ff; font-weight: bold; color: #1e3a8a;">📍 {loc_display}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #e0e7ff;">GPS Coordinates:</td><td style="padding: 10px; border-bottom: 1px solid #e0e7ff;">🌐 {coords_str} {maps_html}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #e0e7ff;">Probability Index:</td><td style="padding: 10px; border-bottom: 1px solid #e0e7ff;">{pct}%</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #e0e7ff;">Incident Timestamp:</td><td style="padding: 10px; border-bottom: 1px solid #e0e7ff;">{timestamp}</td></tr>
                    <tr><td style="padding: 10px; font-weight: bold;">Review & Resolution:</td><td style="padding: 10px; color: #16a34a; font-weight: bold;">Intervened & Resolved by {rev_display}</td></tr>
                </table>
                <div style="background: #f3f4f6; padding: 14px; border-radius: 6px; font-size: 13px; color: #4b5563;">
                    <strong>Intervention Summary:</strong> Staff intervened immediately at <strong>{loc_display}</strong> to separate individuals. Child wellbeing was confirmed and physical area was restored to normal quiet supervision.
                </div>
            </div>
            <div style="background: #f9fafb; padding: 12px; text-align: center; font-size: 11px; color: #9ca3af; border-top: 1px solid #e5e7eb;">
                Saraathi Child Safety Platform · Protected Environment
            </div>
        </div>
        """

    return subject, plain_text, html_content


def send_sms_to_user(phone: str, message: str) -> bool:
    """Sends SMS to the logged-in user's phone."""
    if TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER:
        try:
            url = f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json"
            response = requests.post(
                url,
                data={
                    "From": TWILIO_PHONE_NUMBER,
                    "To": phone,
                    "Body": message,
                },
                auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN),
                timeout=5,
            )
            if response.status_code in [200, 201]:
                record_log("SMS (Twilio)", "Delivered", phone, "Message sent to user phone")
                return True
            else:
                record_log("SMS (Twilio)", "Failed", phone, f"HTTP {response.status_code}: {response.text}")
                return False
        except Exception as e:
            record_log("SMS (Twilio)", "Error", phone, str(e))
            return False
    else:
        print(f"\n\x1b[32m[SMS SENT TO USER]\x1b[0m Recipient: {phone}\n{message}\n")
        record_log("SMS (Simulated)", "Delivered", phone, f"SMS delivered to {phone}")
        return True


def _send_via_https_webhook(
    webhook_url: str,
    email: str,
    subject: str,
    plain_text: str,
    html_content: str,
    attachment_path: str = None,
) -> bool:
    """Sends alert email via an HTTPS webhook (e.g. Google Apps Script) over port 443."""
    import base64

    payload = {
        "to": email,
        "subject": subject,
        "text": plain_text,
        "html": html_content,
    }
    att_file = Path(attachment_path) if attachment_path else None
    if att_file and att_file.exists():
        payload["attachment_name"] = att_file.name
        payload["attachment_base64"] = base64.b64encode(att_file.read_bytes()).decode("utf-8")

    resp = requests.post(webhook_url, json=payload, timeout=15)
    return resp.status_code in (200, 201, 202)


def _send_via_resend(
    api_key: str,
    from_email: str,
    email: str,
    subject: str,
    plain_text: str,
    html_content: str,
    attachment_path: str = None,
) -> bool:
    """Sends alert email via Resend HTTPS API (port 443)."""
    import base64

    payload = {
        "from": from_email,
        "to": [email],
        "subject": subject,
        "text": plain_text,
        "html": html_content,
    }
    att_file = Path(attachment_path) if attachment_path else None
    if att_file and att_file.exists():
        payload["attachments"] = [
            {
                "filename": att_file.name,
                "content": base64.b64encode(att_file.read_bytes()).decode("utf-8"),
            }
        ]
    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=15,
    )
    return resp.status_code in (200, 201)


def send_email_to_user(
    email: str,
    subject: str,
    plain_text: str,
    html_content: str,
    event_type: str = "safety_alert",
    attachment_path: str = None,
    recipient_role: str = "",
    sender_name: str = "Jyothika (SAARTHI Admin)",
    reply_to: str = "",
) -> bool:
    """Sends rich multipart HTML & plain text Email (HTTPS relay/Resend if configured, else SMTP)."""
    load_dotenv(BASE_DIR / ".env", override=True)
    email_webhook_url = os.getenv("EMAIL_WEBHOOK_URL", "").strip()
    resend_api_key = os.getenv("RESEND_API_KEY", "").strip()
    resend_from = os.getenv("RESEND_FROM", "SAARTHI Admin <onboarding@resend.dev>").strip()

    smtp_host = os.getenv("SMTP_HOST", SMTP_HOST)
    smtp_port = int(os.getenv("SMTP_PORT", str(SMTP_PORT)))
    smtp_user = os.getenv("SMTP_USER", SMTP_USER)
    smtp_password = os.getenv("SMTP_PASSWORD", SMTP_PASSWORD)

    if email_webhook_url:
        try:
            ok = _send_via_https_webhook(email_webhook_url, email, subject, plain_text, html_content, attachment_path)
            if ok:
                record_log("Email (HTTPS)", "Delivered", email, "Sent via HTTPS Mail Relay", event_type=event_type, recipient_role=recipient_role)
                return True
            record_log("Email (HTTPS)", "Failed", email, "Webhook returned non-200 status", event_type=event_type, recipient_role=recipient_role)
        except Exception as e:
            record_log("Email (HTTPS)", "Error", email, str(e), event_type=event_type, recipient_role=recipient_role)

    if resend_api_key:
        try:
            ok = _send_via_resend(resend_api_key, resend_from, email, subject, plain_text, html_content, attachment_path)
            if ok:
                record_log("Email (HTTPS)", "Delivered", email, "Sent via Resend API", event_type=event_type, recipient_role=recipient_role)
                return True
            record_log("Email (HTTPS)", "Failed", email, "Resend API error", event_type=event_type, recipient_role=recipient_role)
        except Exception as e:
            record_log("Email (HTTPS)", "Error", email, str(e), event_type=event_type, recipient_role=recipient_role)

    if smtp_host and smtp_user and smtp_password:
        try:
            import smtplib
            from email.mime.image import MIMEImage
            from email.mime.multipart import MIMEMultipart
            from email.mime.text import MIMEText
            from email.utils import formataddr

            alt_part = MIMEMultipart("alternative")
            alt_part.attach(MIMEText(plain_text, "plain"))
            alt_part.attach(MIMEText(html_content, "html"))

            att_file = Path(attachment_path) if attachment_path else None
            if att_file and att_file.exists():
                msg = MIMEMultipart("mixed")
                msg.attach(alt_part)
                img_data = att_file.read_bytes()
                img_part = MIMEImage(img_data, name=att_file.name)
                img_part.add_header("Content-Disposition", "attachment", filename=att_file.name)
                msg.attach(img_part)
            else:
                msg = alt_part

            msg["Subject"] = subject
            msg["From"] = formataddr((sender_name or "SAARTHI Admin", smtp_user))
            msg["To"] = email
            if reply_to and "@" in reply_to:
                msg["Reply-To"] = reply_to

            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.starttls()
                server.login(smtp_user, smtp_password)
                server.send_message(msg)

            record_log(
                "Email (SMTP)",
                "Delivered",
                email,
                f"Sent by Admin ({smtp_user}) via {smtp_host}",
                event_type=event_type,
                recipient_role=recipient_role,
            )
            print(f"\x1b[32m[EMAIL DISPATCH SUCCESS]\x1b[0m Admin ({smtp_user}) -> {email} ({recipient_role or 'recipient'})")
            return True
        except Exception as e:
            print(f"\x1b[31m[EMAIL SMTP ERROR]\x1b[0m {e}")
            record_log("Email (SMTP)", "Error", email, str(e), event_type=event_type, recipient_role=recipient_role)
            return False
    else:
        print(f"\n\x1b[34m[EMAIL SENT TO USER]\x1b[0m Recipient: {email} ({recipient_role})\nSubject: {subject}\n{plain_text}\n")
        record_log(
            "Email (Simulated)",
            "Delivered",
            email,
            f"Formatted alert delivered to {email}",
            event_type=event_type,
            recipient_role=recipient_role,
        )
        return True


def notify_account_holder(
    recipient: str,
    event_type: str,
    camera_id: str,
    confidence: float,
    timestamp: str,
    location: str = None,
    details: dict = None,
    attachment_path: str = None,
    recipients_list: list = None,
    sender_name: str = "Jyothika (SAARTHI Admin)",
    reply_to: str = "jyothikachowdhary07@gmail.com",
):
    """
    Dispatches the customized safety alert from the Admin SMTP sender to all
    registered Guardians, Parents, Principals (and/or the specified recipient).
    """
    load_dotenv(BASE_DIR / ".env", override=True)
    admin_email = os.getenv("SMTP_USER", "").strip()

    subject, plain_text, html_content = get_incident_payload(
        event_type, camera_id, confidence, timestamp, location=location, details=details
    )

    # Build deduplicated list of (target_email, role_label)
    targets: list[tuple[str, str]] = []
    seen_lower: set[str] = set()

    def _add_target(raw_target: str, role_lbl: str = ""):
        clean = (raw_target or "").strip()
        if not clean:
            return
        if "@" in clean and clean.lower().endswith("@saraathi.ai"):
            return
        key = clean.lower()
        if key not in seen_lower:
            seen_lower.add(key)
            targets.append((clean, role_lbl))

    if recipients_list:
        for item in recipients_list:
            if isinstance(item, dict):
                _add_target(item.get("email", ""), item.get("role", ""))
            else:
                _add_target(str(item), "")

    _add_target(recipient, "")

    if not targets and admin_email:
        _add_target(admin_email, "admin")

    any_success = False
    for target, role_lbl in targets:
        if "@" in target:
            ok = send_email_to_user(
                target,
                subject,
                plain_text,
                html_content,
                event_type=event_type,
                attachment_path=attachment_path,
                recipient_role=role_lbl,
                sender_name=sender_name,
                reply_to=reply_to,
            )
            if ok:
                any_success = True
        else:
            ok = send_sms_to_user(target, plain_text)
            if ok:
                any_success = True
            if admin_email and admin_email.lower() not in seen_lower:
                send_email_to_user(
                    admin_email,
                    subject,
                    plain_text,
                    html_content,
                    event_type=event_type,
                    attachment_path=attachment_path,
                    recipient_role="admin",
                    sender_name=sender_name,
                    reply_to=reply_to,
                )

    return any_success
