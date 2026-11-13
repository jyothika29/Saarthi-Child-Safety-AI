import { useState, useEffect } from "react";
import { Icon } from "./Icons";

export default function NotificationAuditView({ API_URL, userContact }) {
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [filterChannel, setFilterChannel] = useState("all");

  async function fetchNotifications() {
    setLoading(true);
    try {
      const resp = await fetch(`${API_URL}/notifications`);
      if (resp.ok) {
        const data = await resp.json();
        setLogs(data.notifications || []);
      }
    } catch (e) {
      console.warn("Could not load notifications:", e);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    fetchNotifications();
    const timer = setInterval(fetchNotifications, 5000);
    return () => clearInterval(timer);
  }, []);

  const filteredLogs = logs.filter((l) => {
    if (filterChannel === "all") return true;
    return (l.channel || "").toLowerCase().includes(filterChannel);
  });

  return (
    <div className="notifications-audit-container">
      {/* HEADER */}
      <div className="tab-view-header">
        <div>
          <h2>Automated Notification & Dispatch Audit</h2>
          <p>Real-time delivery receipts for Emergency Email, SMS & Webhook safety alerts</p>
        </div>
        <div className="header-actions">
          <button className="secondary-btn" onClick={fetchNotifications} disabled={loading}>
            <Icon name="refreshCw" size={14} className={loading ? "spin" : ""} /> Refresh Receipts
          </button>
        </div>
      </div>

      {/* METRIC ROW */}
      <div className="audit-metrics-row">
        <div className="audit-metric-card">
          <div className="audit-icon-wrap icon-cyan">
            <Icon name="bell" size={24} />
          </div>
          <div>
            <h3>{logs.length}</h3>
            <p>Total Dispatches Generated</p>
          </div>
        </div>

        <div className="audit-metric-card">
          <div className="audit-icon-wrap icon-green">
            <Icon name="shieldCheck" size={24} />
          </div>
          <div>
            <h3>{logs.filter(l => (l.status || "").toLowerCase().includes("sent") || (l.status || "").toLowerCase().includes("delivered") || (l.status || "").toLowerCase().includes("dispatched")).length}</h3>
            <p>Confirmed Deliveries</p>
          </div>
        </div>

        <div className="audit-metric-card">
          <div className="audit-icon-wrap icon-purple">
            <Icon name="user" size={24} />
          </div>
          <div>
            <h3 className="recipient-preview">{userContact || "Active Session"}</h3>
            <p>Target Account Recipient</p>
          </div>
        </div>
      </div>

      {/* FILTER BAR */}
      <div className="table-controls-bar">
        <div className="filter-chips">
          <button
            className={`filter-chip ${filterChannel === "all" ? "active-chip" : ""}`}
            onClick={() => setFilterChannel("all")}
          >
            All Channels ({logs.length})
          </button>
          <button
            className={`filter-chip ${filterChannel === "email" ? "active-chip" : ""}`}
            onClick={() => setFilterChannel("email")}
          >
            Email SMTP
          </button>
          <button
            className={`filter-chip ${filterChannel === "sms" ? "active-chip" : ""}`}
            onClick={() => setFilterChannel("sms")}
          >
            SMS Gateway
          </button>
          <button
            className={`filter-chip ${filterChannel === "webhook" ? "active-chip" : ""}`}
            onClick={() => setFilterChannel("webhook")}
          >
            Webhooks
          </button>
        </div>
        <span className="count-pill">Showing {filteredLogs.length} receipts</span>
      </div>

      {/* RECEIPTS TABLE */}
      {filteredLogs.length === 0 ? (
        <div className="empty-state-card">
          <Icon name="bell" size={44} className="empty-icon" />
          <h4>No Notification Receipts Yet</h4>
          <p>When high-confidence hazards (≥65%) or reviewed incidents trigger alerts, delivery logs appear here in real time.</p>
        </div>
      ) : (
        <div className="table-wrapper">
          <table className="custom-table">
            <thead>
              <tr>
                <th>Receipt ID</th>
                <th>Target Recipient</th>
                <th>Safety Event</th>
                <th>Channel</th>
                <th>Status</th>
                <th>Timestamp</th>
              </tr>
            </thead>
            <tbody>
              {filteredLogs.map((log, idx) => (
                <tr key={log.id || idx}>
                  <td>#{log.id || (idx + 1)}</td>
                  <td>
                    <strong>{log.recipient || userContact || "Account Holder"}</strong>
                  </td>
                  <td>
                    <span className="event-tag">
                      {log.event_type ? log.event_type.replace(/_/g, " ").toUpperCase() : "SAFETY ALERT"}
                    </span>
                  </td>
                  <td>
                    <span className="badge-pill badge-blue">
                      {log.channel ? log.channel.toUpperCase() : "EMAIL"}
                    </span>
                  </td>
                  <td>
                    <span className="badge-pill badge-green">
                      <Icon name="check" size={12} /> {log.status || "DISPATCHED"}
                    </span>
                  </td>
                  <td>
                    <span className="timestamp-badge">
                      <Icon name="clock" size={12} />{" "}
                      {log.timestamp ? new Date(log.timestamp).toLocaleString() : "Just now"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
