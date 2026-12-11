import { useState, useRef, useEffect } from "react";
import { Icon } from "./Icons";

function get24HourTime() {
  const now = new Date();
  const h = String(now.getHours()).padStart(2, "0");
  const m = String(now.getMinutes()).padStart(2, "0");
  const s = String(now.getSeconds()).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

function format24h(isoString) {
  if (!isoString) return "--:--:--";
  const d = new Date(isoString);
  const h = String(d.getHours()).padStart(2, "0");
  const m = String(d.getMinutes()).padStart(2, "0");
  const s = String(d.getSeconds()).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

export default function LiveCameraPanel({
  streamReady,
  streamStatus,
  checkStream,
  currentLocationStr,
  STREAM_URL,
  events = [],
  userContact = "",
  onReviewEvent,
}) {
  const [selectedCam, setSelectedCam] = useState("camera_01");
  const [switching, setSwitching] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [showReticle, setShowReticle] = useState(true);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [snapshotFlash, setSnapshotFlash] = useState(false);
  const [sysTime, setSysTime] = useState(get24HourTime);
  const cameraContainerRef = useRef(null);

  // Switch the active physical camera via the AI engine stream API
  async function switchCamera(camId) {
    if (camId === selectedCam || switching) return;
    setSwitching(true);
    setSelectedCam(camId);
    try {
      await fetch(
        `${STREAM_URL}/switch_camera?camera_id=${encodeURIComponent(camId)}`,
        { method: "POST" }
      );
    } catch (err) {
      console.warn("[CamSwitch] Could not reach stream server:", err);
    } finally {
      // Give the stream server ~1.5s to open the new capture device before
      // allowing another switch (avoids rapid double-clicks)
      setTimeout(() => setSwitching(false), 1500);
    }
  }

  // Live ticking 24-hour clock that updates every second
  useEffect(() => {
    const timer = setInterval(() => {
      setSysTime(get24HourTime());
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  // Sync fullscreen change events
  useEffect(() => {
    function handleFullscreenChange() {
      setIsFullscreen(!!document.fullscreenElement);
    }
    document.addEventListener("fullscreenchange", handleFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", handleFullscreenChange);
  }, []);

  // Digital zoom toggle
  function cycleZoom() {
    if (zoomLevel === 1) setZoomLevel(1.5);
    else if (zoomLevel === 1.5) setZoomLevel(2.0);
    else setZoomLevel(1);
  }

  // Toggle fullscreen mode
  function toggleFullscreen() {
    if (!cameraContainerRef.current) return;
    if (!document.fullscreenElement) {
      cameraContainerRef.current.requestFullscreen().catch(() => {});
    } else {
      document.exitFullscreen().catch(() => {});
    }
  }

  // Capture snapshot of the current stream
  function captureSnapshot() {
    setSnapshotFlash(true);
    setTimeout(() => setSnapshotFlash(false), 300);

    const img = document.getElementById("live-stream-img");
    if (!img) return;

    try {
      const canvas = document.createElement("canvas");
      canvas.width = img.naturalWidth || 640;
      canvas.height = img.naturalHeight || 480;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

      // Watermark
      ctx.fillStyle = "rgba(0,0,0,0.65)";
      ctx.fillRect(0, canvas.height - 36, canvas.width, 36);
      ctx.fillStyle = "#00f2fe";
      ctx.font = "bold 14px monospace";
      ctx.fillText(
        `SARAATHI AI SURVEILLANCE • ${selectedCam.toUpperCase()} • 24H: ${get24HourTime()} • ${new Date().toISOString().slice(0, 10)}`,
        16,
        canvas.height - 13
      );

      const link = document.createElement("a");
      link.download = `saraathi-incident-${Date.now()}.png`;
      link.href = canvas.toDataURL("image/png");
      link.click();
    } catch {
      alert("Snapshot captured! (Stream security restricts automatic canvas export)");
    }
  }

  // Find any pending critical threat (violence or fire)
  const pendingCritical = events.find(
    (e) =>
      e.review_status === "pending_review" &&
      (e.event_type === "violence_detected" || e.event_type === "fire_detected")
  );

  // Latest 4 detections for the sidebar ticker
  const recentDetections = events.slice(0, 4);

  return (
    <section className="camera-command-panel">
      {/* PANEL HEADER WITH CONTROLS & CAM SELECTOR */}
      <div className="camera-header-bar">
        <div className="camera-title-group">
          <div className="cam-rec-indicator">
            <span className={`rec-dot ${streamReady ? "blinking-rec" : "offline-dot"}`} />
            <span className="rec-text">{streamReady ? "LIVE FEED" : "STANDBY"}</span>
          </div>
          <div className="camera-meta">
            <h2>Surveillance Vision Stream</h2>
            <p>
              <Icon name="mapPin" size={13} /> {currentLocationStr || "GPS Calibrating..."}
            </p>
          </div>
        </div>

        {/* CAM SELECTOR TABS */}
        <div className="cam-selector-tabs">
          <button
            className={`cam-tab ${selectedCam === "camera_01" ? "active-cam" : ""}`}
            onClick={() => switchCamera("camera_01")}
            disabled={switching}
          >
            <Icon name="video" size={14} /> CAM-01 (Play Area)
          </button>
          <button
            className={`cam-tab ${selectedCam === "camera_02" ? "active-cam" : ""} ${switching && selectedCam === "camera_02" ? "cam-tab-switching" : ""}`}
            onClick={() => switchCamera("camera_02")}
            disabled={switching}
          >
            <Icon name="video" size={14} /> CAM-02 (Classroom){switching && selectedCam === "camera_02" ? " ⟳" : ""}
          </button>
          <button
            className={`cam-tab ${selectedCam === "camera_03" ? "active-cam" : ""} ${switching && selectedCam === "camera_03" ? "cam-tab-switching" : ""}`}
            onClick={() => switchCamera("camera_03")}
            disabled={switching}
          >
            <Icon name="video" size={14} /> CAM-03 (Gate){switching && selectedCam === "camera_03" ? " ⟳" : ""}
          </button>
        </div>

        {/* STREAM TELEMETRY PILLS */}
        <div className="stream-telemetry">
          <span className="telemetry-pill">
            <Icon name="cpu" size={13} /> YOLOv8 + ConvNeXt
          </span>
          <span className={`telemetry-pill ${streamReady ? "telemetry-online" : "telemetry-offline"}`}>
            <Icon name="radio" size={13} /> {streamStatus}
          </span>
        </div>
      </div>

      {/* TWO-COLUMN COMMAND LAYOUT: VIDEO FEED + TELEMETRY DETAILS */}
      <div className="camera-layout-grid">
        {/* LEFT COLUMN: LIVE VIDEO VIEWPORT */}
        <div
          className={`camera-viewport ${snapshotFlash ? "snapshot-flash" : ""} ${isFullscreen ? "viewport-fullscreen" : ""}`}
          ref={cameraContainerRef}
        >
          {/* HUD OVERLAY */}
          {showReticle && (
            <div className="hud-overlay">
              {/* Corner Targeting Brackets */}
              <div className="hud-corner hud-top-left" />
              <div className="hud-corner hud-top-right" />
              <div className="hud-corner hud-bottom-left" />
              <div className="hud-corner hud-bottom-right" />

              {/* Tactical Crosshair */}
              <div className="hud-center-reticle">
                <div className="crosshair-h" />
                <div className="crosshair-v" />
                <div className="reticle-ring" />
              </div>

              {/* Scanlines Effect */}
              <div className="hud-scanlines" />

              {/* Top Telemetry Overlay */}
              <div className="hud-top-bar">
                <span className="hud-tag hud-glow">
                  AI SENTINEL ONLINE • 640×480 (VGA) • 30 FPS
                </span>
                <span className="hud-tag hud-time">
                  SYS TIME: {sysTime}
                </span>
              </div>

              {/* Bottom Telemetry Overlay */}
              <div className="hud-bottom-bar">
                <span className="hud-tag">
                  NODE: {selectedCam.toUpperCase()}
                </span>
                <span className="hud-tag">
                  ZOOM: {zoomLevel.toFixed(1)}X
                </span>
              </div>
            </div>
          )}

          {/* VIDEO FEED OR STANDBY PLACEHOLDER */}
          <div className="camera-media-frame">
            {streamReady ? (
              <img
                id="live-stream-img"
                className="live-video-stream"
                src={`${STREAM_URL}/video_feed`}
                alt="Saarthi live safety surveillance feed"
                style={{
                  transform: `scale(${zoomLevel})`,
                  transition: "transform 0.25s ease-out",
                }}
              />
            ) : (
              <div className="camera-standby-screen">
                <div className="standby-radar">
                  <div className="radar-sweep" />
                  <Icon name="videoOff" size={48} className="standby-icon" />
                </div>
                <h3>Camera Stream Offline or Standby</h3>
                <p>
                  The AI Detection Engine (Violence, Fire & Smoke) is ready. Start the
                  unified camera runner or click below to check connection.
                </p>
                <div className="standby-actions">
                  <button className="standby-btn" onClick={checkStream}>
                    <Icon name="refreshCw" size={15} /> Reconnect Camera
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* TACTICAL FLOATING CONTROL BAR */}
          <div className="camera-hud-controls">
            <button
              className={`hud-ctrl-btn ${showReticle ? "active-ctrl" : ""}`}
              onClick={() => setShowReticle(!showReticle)}
              title="Toggle Tactical Reticle & Scanlines"
            >
              <Icon name="crosshair" size={16} /> HUD
            </button>

            <button
              className="hud-ctrl-btn"
              onClick={cycleZoom}
              title="Cycle Digital Zoom (1x, 1.5x, 2x)"
            >
              <Icon name="zoomIn" size={16} /> {zoomLevel}x
            </button>

            <button
              className="hud-ctrl-btn"
              onClick={captureSnapshot}
              title="Capture Incident Frame Snapshot"
            >
              <Icon name="camera" size={16} /> Snapshot
            </button>

            <button
              className="hud-ctrl-btn"
              onClick={toggleFullscreen}
              title="Toggle Fullscreen Surveillance"
            >
              <Icon name="maximize" size={16} /> Fullscreen
            </button>
          </div>
        </div>

        {/* RIGHT COLUMN: SURVEILLANCE TELEMETRY & LIVE DETAILS */}
        <aside className="camera-telemetry-sidebar">
          {/* 1. REAL-TIME THREAT & SAFETY STATUS CARD */}
          <div className={`telemetry-side-card ${pendingCritical ? "threat-card-alert" : "threat-card-safe"}`}>
            <div className="side-card-top">
              <span className="side-card-eyebrow">
                <Icon name="activity" size={12} /> LIVE NODE SECURITY STATE
              </span>
              <span className="side-timestamp-pill">{sysTime}</span>
            </div>

            {pendingCritical ? (
              <div className="threat-status-body">
                <div className="threat-header-row">
                  <div className="threat-icon-badge alert-pulse">
                    <Icon name="alertTriangle" size={20} color="#ffffff" />
                  </div>
                  <div>
                    <h3 className="threat-heading">CRITICAL HAZARD DETECTED</h3>
                    <span className="threat-sub">
                      {pendingCritical.event_type.replace(/_/g, " ").toUpperCase()} ({(Number(pendingCritical.confidence || 0) * 100).toFixed(1)}%)
                    </span>
                  </div>
                </div>
                {onReviewEvent && (
                  <button
                    className="side-resolve-btn"
                    onClick={() => onReviewEvent(pendingCritical.id, pendingCritical.event_type)}
                  >
                    <Icon name="shieldCheck" size={14} /> Review & Acknowledge
                  </button>
                )}
              </div>
            ) : (
              <div className="threat-status-body">
                <div className="threat-header-row">
                  <div className="threat-icon-badge safe-pulse">
                    <Icon name="shieldCheck" size={20} color="#10b981" />
                  </div>
                  <div>
                    <h3 className="threat-heading text-safe">STATUS: SAFE / NORMAL</h3>
                    <span className="threat-sub">All AI vision models reporting nominal baseline</span>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* 2. NEURAL VISION MODELS ACTIVE PIPELINE */}
          <div className="telemetry-side-card">
            <div className="side-card-top">
              <span className="side-card-eyebrow">
                <Icon name="cpu" size={12} /> EDGE AI MODEL TELEMETRY
              </span>
              <span className="badge-pill badge-cyan">3 Active Models</span>
            </div>

            <div className="neural-pipeline-list">
              <div className="neural-pipeline-item">
                <div className="pipeline-item-icon icon-red">
                  <Icon name="violence" size={14} />
                </div>
                <div className="pipeline-item-info">
                  <strong>Violence & Abuse Guard</strong>
                  <span>ConvNeXt + LSTM (16-frame window)</span>
                </div>
                <span className="pipeline-status-tag tag-green">Scanning</span>
              </div>

              <div className="neural-pipeline-item">
                <div className="pipeline-item-icon icon-orange">
                  <Icon name="flame" size={14} />
                </div>
                <div className="pipeline-item-info">
                  <strong>Fire & Smoke Detection</strong>
                  <span>YOLOv8 Nano (Thermal & Optical)</span>
                </div>
                <span className="pipeline-status-tag tag-green">Nominal</span>
              </div>

              <div className="neural-pipeline-item">
                <div className="pipeline-item-icon icon-blue">
                  <Icon name="user" size={14} />
                </div>
                <div className="pipeline-item-info">
                  <strong>Facial Biometrics & Security</strong>
                  <span>YuNet + SFace (&gt;10s Loitering Guard)</span>
                </div>
                <span className="pipeline-status-tag tag-green">Active Monitoring</span>
              </div>
            </div>
          </div>

          {/* 3. HARDWARE & STREAM DIAGNOSTICS */}
          <div className="telemetry-side-card">
            <div className="side-card-top">
              <span className="side-card-eyebrow">
                <Icon name="radio" size={12} /> STREAM NODE METRICS
              </span>
              <span className="telemetry-online">● 30.0 FPS</span>
            </div>

            <div className="stream-specs-grid">
              <div className="spec-item">
                <span className="spec-label">RESOLUTION</span>
                <span className="spec-value">640 × 480 (VGA 4:3)</span>
              </div>
              <div className="spec-item">
                <span className="spec-label">EST. LATENCY</span>
                <span className="spec-value text-cyan">~24 ms (Direct IP)</span>
              </div>
              <div className="spec-item spec-item-full">
                <span className="spec-label">DEVICE GEO</span>
                <span className="spec-value spec-geo" title={currentLocationStr}>
                  {currentLocationStr || "GPS Calibrating..."}
                </span>
              </div>
              <div className="spec-item spec-item-full">
                <span className="spec-label">DISPATCH ROUTING</span>
                <span className="spec-value text-purple" title={userContact}>
                  {userContact ? `${userContact} (15m auto)` : "Active Session (15m auto)"}
                </span>
              </div>
            </div>
          </div>

          {/* 4. RECENT LIVE DETECTIONS TICKER */}
          <div className="telemetry-side-card side-card-flex">
            <div className="side-card-top">
              <span className="side-card-eyebrow">
                <Icon name="activity" size={12} /> RECENT INCIDENT STREAM
              </span>
              <span className="side-count-tag">{events.length} Total</span>
            </div>

            {recentDetections.length === 0 ? (
              <div className="side-empty-ticker">
                <Icon name="shieldCheck" size={24} color="#10b981" />
                <p>No safety incidents recorded. All sectors clear.</p>
              </div>
            ) : (
              <div className="recent-ticker-list">
                {recentDetections.map((ev) => {
                  const isPending = ev.review_status === "pending_review";
                  return (
                    <div key={ev.id} className={`ticker-item ${isPending ? "ticker-item-pending" : ""}`}>
                      <div className="ticker-item-main">
                        <span className={`event-icon-dot dot-${ev.event_type}`} />
                        <div className="ticker-item-details">
                          <strong>{ev.event_type.replace(/_/g, " ").toUpperCase()}</strong>
                          <span className="ticker-time">
                            <Icon name="clock" size={10} /> {format24h(ev.event_timestamp)}
                          </span>
                        </div>
                      </div>

                      <div className="ticker-item-actions">
                        <span className="ticker-conf">
                          {(Number(ev.confidence || 0) * 100).toFixed(0)}%
                        </span>
                        {isPending && onReviewEvent ? (
                          <button
                            className="ticker-resolve-btn"
                            onClick={() => onReviewEvent(ev.id, ev.event_type)}
                            title="Resolve this event"
                          >
                            Resolve
                          </button>
                        ) : (
                          <span className="ticker-done-badge">✓</span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </aside>
      </div>
    </section>
  );
}
