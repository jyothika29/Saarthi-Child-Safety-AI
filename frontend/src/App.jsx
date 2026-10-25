
import { useEffect, useState } from "react";
import "./App.css";

const API_URL = "http://127.0.0.1:8000";
const STREAM_URL = "http://127.0.0.1:8001";
const CAMERA_ID = "camera_01";

function App() {
  const [events, setEvents] = useState([]);
  const [status, setStatus] = useState("Connecting...");
  const [streamStatus, setStreamStatus] = useState("Checking...");
  const [streamReady, setStreamReady] = useState(false);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState(null);

  async function fetchEvents() {
    try {
      const response = await fetch(`${API_URL}/events?limit=100`);

      if (!response.ok) {
        throw new Error(`API returned ${response.status}`);
      }

      const data = await response.json();
      setEvents(data.events || []);
      setStatus("Connected");
      setError("");
      setLastUpdated(new Date());
    } catch (err) {
      setStatus("Disconnected");
      setError(err.message);
    }
  }

  async function checkStream() {
    try {
      const response = await fetch(`${STREAM_URL}/stream_health`);

      if (!response.ok) {
        throw new Error("Stream server unavailable");
      }

      const data = await response.json();
      const ready = data.stream_ready === true;

      setStreamReady(ready);
      setStreamStatus(ready ? "Online" : "Waiting for camera");
    } catch {
      setStreamReady(false);
      setStreamStatus("Offline");
    }
  }

  useEffect(() => {
    fetchEvents();
    checkStream();

    const eventTimer = setInterval(fetchEvents, 5000);
    const streamTimer = setInterval(checkStream, 3000);

    return () => {
      clearInterval(eventTimer);
      clearInterval(streamTimer);
    };
  }, []);

  const averageConfidence = events.length
    ? (
        (events.reduce(
          (sum, event) => sum + Number(event.confidence || 0),
          0
        ) / events.length) *
        100
      ).toFixed(1)
    : "0.0";

  const pendingCount = events.filter(
    (event) => event.review_status === "pending_review"
  ).length;

  const fireCount = events.filter(
    (event) => event.event_type === "fire_detected"
  ).length;

  const smokeCount = events.filter(
    (event) => event.event_type === "smoke_detected"
  ).length;

  const unknownCount = events.filter(
    (event) => event.event_type === "unknown_person"
  ).length;

  return (
    <main className="dashboard">
      <header className="topbar">
        <div>
          <p className="eyebrow">AI SAFETY MONITORING</p>
          <h1>Saraathi</h1>
          <p className="subtitle">
            Child Safety Detection Dashboard
          </p>
        </div>

        <div className="connection">
          <span
            className={`status-dot ${
              status === "Connected" ? "online" : "offline"
            }`}
          />
          API: {status}
        </div>
      </header>

      {error && (
        <div className="error-banner">
          Cannot load events: {error}. Check FastAPI and CORS.
        </div>
      )}

      <section className="stats">
        <article className="stat-card">
          <p>Total detections</p>
          <h2>{events.length}</h2>
          <span>Latest 100 events retrieved</span>
        </article>

        <article className="stat-card">
          <p>Average confidence</p>
          <h2>{averageConfidence}%</h2>
          <span>Across retrieved detections</span>
        </article>

        <article className="stat-card">
          <p>Pending review</p>
          <h2>{pendingCount}</h2>
          <span>Events awaiting review</span>
        </article>

        <article className="stat-card">
          <p>Fire / Smoke</p>
          <h2>{fireCount} / {smokeCount}</h2>
          <span>Recorded fire and smoke events</span>
        </article>

        <article className="stat-card">
          <p>Unknown-person events</p>
          <h2>{unknownCount}</h2>
          <span>Recorded events, not live detection status</span>
        </article>
      </section>

      <section className="camera-panel">
        <div className="panel-heading">
          <div>
            <h2>Live Camera</h2>
            <p>Camera ID: {CAMERA_ID}</p>
          </div>

          <span className={`review-status ${
            streamReady ? "online-label" : ""
          }`}>
            {streamStatus}
          </span>
        </div>

        <div className="camera-frame">
          {streamReady ? (
            <img
              className="live-video"
              src={`${STREAM_URL}/video_feed`}
              alt="Saraathi live camera with AI detection overlays"
            />
          ) : (
            <div className="camera-placeholder">
              <div className="camera-icon">◉</div>
              <h3>Camera stream unavailable</h3>
              <p>
                Start the fire/smoke detection engine and make sure
                the webcam is open.
              </p>
              <button onClick={checkStream}>
                Check camera again
              </button>
            </div>
          )}
        </div>

        <p className="camera-note">
          Stream status indicates frame availability. It does not
          confirm that every AI detection is accurate.
        </p>
      </section>

      <section className="events-panel">
        <div className="panel-heading">
          <div>
            <h2>Detection History</h2>
            <p>
              Automatically refreshes every 5 seconds
              {lastUpdated
                ? ` · Updated ${lastUpdated.toLocaleTimeString()}`
                : ""}
            </p>
          </div>

          <button onClick={fetchEvents}>Refresh Events</button>
        </div>

        {events.length === 0 ? (
          <p className="empty">
            {error ? "Unable to load events." : "No detection events found."}
          </p>
        ) : (
          <div className="table-wrapper">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Event</th>
                  <th>Camera</th>
                  <th>Confidence</th>
                  <th>Timestamp</th>
                  <th>Status</th>
                </tr>
              </thead>

              <tbody>
                {events.map((event) => (
                  <tr key={event.id}>
                    <td>{event.id}</td>
                    <td>{event.event_type}</td>
                    <td>{event.camera_id}</td>
                    <td>
                      {(Number(event.confidence || 0) * 100).toFixed(1)}%
                    </td>
                    <td>
                      {event.event_timestamp
                        ? new Date(event.event_timestamp).toLocaleString()
                        : "Unavailable"}
                    </td>
                    <td>
                      <span className="review-status">
                        {event.review_status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <footer>
        Saraathi AI Child Safety App · FastAPI · PostgreSQL
      </footer>
    </main>
  );
}

export default App;
