import { useState, useEffect } from "react";
import { Icon } from "./Icons";

export default function SystemDiagnosticsView({
  API_URL,
  STREAM_URL,
  userContact,
  handleManualReset,
}) {
  const [apiHealth, setApiHealth] = useState("Checking...");
  const [dbHealth, setDbHealth] = useState("Checking...");
  const [streamHealth, setStreamHealth] = useState("Checking...");
  const [pingLatency, setPingLatency] = useState(null);
  const [escalateMsg, setEscalateMsg] = useState("");
  const [testing, setTesting] = useState(false);

  async function runDiagnostics() {
    setTesting(true);
    const start = performance.now();

    // Check FastAPI & DB
    try {
      const resp = await fetch(`${API_URL}/health`);
      const dur = Math.round(performance.now() - start);
      setPingLatency(dur);

      if (resp.ok) {
        const data = await resp.json();
        setApiHealth("Operational (200 OK)");
        setDbHealth(
          data.database === "connected"
            ? `Connected (${(data.dialect || "sqlite").toUpperCase()})`
            : "Disconnected"
        );
      } else {
        setApiHealth(`Degraded (${resp.status})`);
        setDbHealth("Unknown");
      }
    } catch {
      setApiHealth("Offline / Connection Refused");
      setDbHealth("Unreachable");
    }

    // Check Stream Server
    try {
      const respStream = await fetch(`${STREAM_URL}/stream_health`);
      if (respStream.ok) {
        const data = await respStream.json();
        setStreamHealth(data.stream_ready ? "Online (Active Feed)" : "Standby (Awaiting Camera)");
      } else {
        setStreamHealth("Standby / Port Available");
      }
    } catch {
      setStreamHealth("Offline");
    }

    setTesting(false);
  }

  useEffect(() => {
    runDiagnostics();
  }, []);

  async function triggerAutoEscalationCheck() {
    try {
      const resp = await fetch(`${API_URL}/events/check-auto-escalate`, { method: "POST" });
      if (resp.ok) {
        setEscalateMsg("✓ 15-minute auto-escalation check cycle evaluated successfully.");
        setTimeout(() => setEscalateMsg(""), 5000);
      }
    } catch (e) {
      setEscalateMsg(`Failed: ${e.message}`);
    }
  }

  return (
    <div className="diagnostics-container">
      {/* HEADER */}
      <div className="tab-view-header">
        <div>
          <h2>AI Engine & System Diagnostics</h2>
          <p>Real-time architectural node health, database status, and neural model telemetry</p>
        </div>
        <div className="header-actions">
          <button className="primary-btn" onClick={runDiagnostics} disabled={testing}>
            <Icon name="refreshCw" size={14} className={testing ? "spin" : ""} /> Run Node Ping
          </button>
        </div>
      </div>

      {escalateMsg && (
        <div className="dispatch-success-banner">
          <Icon name="checkCircle" size={16} /> {escalateMsg}
        </div>
      )}

      {/* SERVICE HEALTH GRID */}
      <div className="diagnostics-grid">
        <div className="diag-card">
          <div className="diag-top">
            <span className="diag-title">FastAPI Backend Gateway</span>
            <span className={`status-tag ${apiHealth.includes("Operational") ? "tag-green" : "tag-red"}`}>
              {apiHealth.includes("Operational") ? "HEALTHY" : "CHECK REQUIRED"}
            </span>
          </div>
          <div className="diag-value">{apiHealth}</div>
          <div className="diag-meta">
            <span>Latency: {pingLatency !== null ? `${pingLatency} ms` : "Calculating..."}</span>
            <span>Target: {API_URL}</span>
          </div>
        </div>

        <div className="diag-card">
          <div className="diag-top">
            <span className="diag-title">PostgreSQL Database</span>
            <span className={`status-tag ${dbHealth.includes("Connected") ? "tag-green" : "tag-red"}`}>
              {dbHealth.includes("Connected") ? "CONNECTED" : "OFFLINE"}
            </span>
          </div>
          <div className="diag-value">{dbHealth}</div>
          <div className="diag-meta">
            <span>Pool: SQLAlchemy Engine</span>
            <span>Tables: safety_events, users, attendance</span>
          </div>
        </div>

        <div className="diag-card">
          <div className="diag-top">
            <span className="diag-title">AI Vision Video Streamer</span>
            <span className={`status-tag ${streamHealth.includes("Online") ? "tag-green" : "tag-blue"}`}>
              {streamHealth.includes("Online") ? "LIVE STREAM" : "STANDBY"}
            </span>
          </div>
          <div className="diag-value">{streamHealth}</div>
          <div className="diag-meta">
            <span>Endpoint: {STREAM_URL}/video_feed</span>
            <span>Protocol: MJPEG over HTTP</span>
          </div>
        </div>

        <div className="diag-card">
          <div className="diag-top">
            <span className="diag-title">Active Account Routing</span>
            <span className="status-tag tag-purple">AUTHENTICATED</span>
          </div>
          <div className="diag-value">{userContact || "No active session"}</div>
          <div className="diag-meta">
            <span>Session: Dynamic Notification Sync</span>
            <span>Target: SMS / SMTP Gateway</span>
          </div>
        </div>
      </div>

      {/* NEURAL MODEL ARCHITECTURE MATRIX */}
      <div className="models-architecture-card">
        <div className="chart-header">
          <div>
            <h3>Active Neural Model Pipeline</h3>
            <p>Edge AI vision models loaded in the detection loop</p>
          </div>
          <span className="badge-pill badge-cyan">
            <Icon name="cpu" size={14} /> Multi-Model Architecture
          </span>
        </div>

        <div className="model-rows">
          <div className="model-row">
            <div className="model-icon-badge">
              <Icon name="violence" size={18} />
            </div>
            <div className="model-info">
              <strong>Violence & Physical Abuse Detection</strong>
              <p>ConvNeXt-Tiny + Temporal LSTM / 16-frame sliding window (Trained on RWF-2000)</p>
            </div>
            <div className="model-stats">
              <span className="badge-pill badge-green">Frozen Backbone Best</span>
              <code>PyTorch / GPU</code>
            </div>
          </div>

          <div className="model-row">
            <div className="model-icon-badge">
              <Icon name="flame" size={18} />
            </div>
            <div className="model-info">
              <strong>Fire & Smoke Detection</strong>
              <p>YOLOv8 Nano custom fine-tuned on industrial fire/smoke datasets</p>
            </div>
            <div className="model-stats">
              <span className="badge-pill badge-green">YOLOv8n</span>
              <code>Ultralytics / ONNX</code>
            </div>
          </div>

          <div className="model-row">
            <div className="model-icon-badge">
              <Icon name="user" size={18} />
            </div>
            <div className="model-info">
              <strong>Facial Detection & Recognition</strong>
              <p>OpenCV YuNet (5-point landmarks) + SFace Deep Embedding 128-d vector matching</p>
            </div>
            <div className="model-stats">
              <span className="badge-pill badge-green">SFace + YuNet</span>
              <code>ONNX Runtime</code>
            </div>
          </div>
        </div>
      </div>

      {/* SYSTEM ACTIONS & MAINTENANCE */}
      <div className="diagnostics-maintenance-row">
        <div className="maint-card">
          <h4>Auto-Escalation Engine</h4>
          <p>
            Evaluates pending detections older than 15 minutes with &lt;65% confidence,
            automatically resolving and sending email dispatches to {userContact || "the user"}.
          </p>
          <button className="secondary-btn" onClick={triggerAutoEscalationCheck}>
            <Icon name="clock" size={14} /> Force Check Escalations Now
          </button>
        </div>

        <div className="maint-card">
          <h4>Database Session Reset</h4>
          <p>
            Clear current detection history, attendance records, and dispatch audit logs to
            start a clean test session.
          </p>
          <button className="danger-btn" onClick={handleManualReset}>
            <Icon name="trash" size={14} /> Reset Session Data
          </button>
        </div>
      </div>
    </div>
  );
}
