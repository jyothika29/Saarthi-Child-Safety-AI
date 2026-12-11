import { useState, useEffect } from "react";
import { Icon } from "./Icons";

export default function NotificationAuditView({ API_URL, userContact, userRole = "admin" }) {
  const [logs, setLogs] = useState([]);
  const [recipients, setRecipients] = useState([]);
  const [senderEmail, setSenderEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [filterChannel, setFilterChannel] = useState("all");

  // Add Recipient form (Admin only)
  const [recName, setRecName] = useState("");
  const [recEmail, setRecEmail] = useState("");
  const [recRole, setRecRole] = useState("guardian");
  const [recPhone, setRecPhone] = useState("");
  const [savingRec, setSavingRec] = useState(false);
  const [recMsg, setRecMsg] = useState("");

  const isAdmin = userRole === "admin";

  async function fetchNotifications() {
    setLoading(true);
    try {
      const [respNotif, respRec] = await Promise.all([
        fetch(`${API_URL}/notifications`),
        fetch(`${API_URL}/recipients`),
      ]);
      if (respNotif.ok) {
        const data = await respNotif.json();
        setLogs(data.notifications || []);
      }
      if (respRec.ok) {
        const dataRec = await respRec.json();
        setRecipients(dataRec.recipients || []);
        setSenderEmail(dataRec.sender_email || "");
      }
    } catch (e) {
      console.warn("Could not load notifications/recipients:", e);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    fetchNotifications();
    const timer = setInterval(fetchNotifications, 5000);
    return () => clearInterval(timer);
  }, []);

  async function handleAddRecipient(e) {
    e.preventDefault();
    if (!recEmail.trim()) return;
    setSavingRec(true);
    setRecMsg("");
    try {
      const resp = await fetch(`${API_URL}/recipients`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: recName.trim(),
          email: recEmail.trim(),
          role: recRole,
          phone: recPhone.trim(),
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Could not add recipient");
      setRecMsg(data.message || "Recipient added.");
      setRecName("");
      setRecEmail("");
      setRecPhone("");
      fetchNotifications();
    } catch (err) {
      setRecMsg(`Error: ${err.message}`);
    } finally {
      setSavingRec(false);
    }
  }

  async function handleToggleRecipient(id) {
    try {
      const resp = await fetch(`${API_URL}/recipients/${id}/toggle`, { method: "PATCH" });
      if (resp.ok) fetchNotifications();
    } catch {}
  }

  async function handleDeleteRecipient(id) {
    if (!confirm("Remove this recipient from safety alert mails?")) return;
    try {
      const resp = await fetch(`${API_URL}/recipients/${id}`, { method: "DELETE" });
      if (resp.ok) fetchNotifications();
    } catch {}
  }

  const filteredLogs = logs.filter((l) => {
    if (filterChannel === "all") return true;
    return (l.channel || "").toLowerCase().includes(filterChannel);
  });

  const activeRecipientCount = recipients.filter((r) => r.active).length;

  return (
    <div className="notifications-audit-container">
      {/* HEADER */}
      <div className="tab-view-header">
        <div>
          <h2>Automated Mail Dispatch &amp; Recipient Access</h2>
          <p>
            Admin dispatches hazard alerts to all active registered Guardians, Parents, and Principals
          </p>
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
            <Icon name="mail" size={24} />
          </div>
          <div>
            <h3 className="recipient-preview">{senderEmail || "Configured SMTP"}</h3>
            <p>Admin Mail Sender (From)</p>
          </div>
        </div>

        <div className="audit-metric-card">
          <div className="audit-icon-wrap icon-green">
            <Icon name="users" size={24} />
          </div>
          <div>
            <h3>{activeRecipientCount} / {recipients.length}</h3>
            <p>Active Guardians / Parents / Principals</p>
          </div>
        </div>

        <div className="audit-metric-card">
          <div className="audit-icon-wrap icon-purple">
            <Icon name="bell" size={24} />
          </div>
          <div>
            <h3>{logs.length}</h3>
            <p>Total Alert Mails Dispatched</p>
          </div>
        </div>
      </div>

      {/* REGISTERED RECIPIENTS CARD (GUARDIAN, PARENT, PRINCIPAL) */}
      <div className="recipients-management-card">
        <div className="chart-header">
          <div>
            <h3>Registered Mail Recipients (Guardian, Parent &amp; Principal)</h3>
            <p>
              {isAdmin
                ? "Add or manage who receives safety alert emails sent by Admin"
                : "Accounts registered below receive automated safety alert emails from Admin"}
            </p>
          </div>
          <span className="badge-pill badge-cyan">
            <Icon name="shieldCheck" size={14} /> {activeRecipientCount} Active Receivers
          </span>
        </div>

        {isAdmin && (
          <form className="add-recipient-form" onSubmit={handleAddRecipient}>
            <input
              type="text"
              placeholder="Full Name (optional)"
              value={recName}
              onChange={(e) => setRecName(e.target.value)}
            />
            <input
              type="email"
              placeholder="Recipient Email (e.g. parent@school.org)"
              value={recEmail}
              onChange={(e) => setRecEmail(e.target.value)}
              required
            />
            <select value={recRole} onChange={(e) => setRecRole(e.target.value)}>
              <option value="guardian">Guardian</option>
              <option value="parent">Parent</option>
              <option value="principal">Principal</option>
            </select>
            <input
              type="tel"
              placeholder="Phone (optional)"
              value={recPhone}
              onChange={(e) => setRecPhone(e.target.value)}
            />
            <button type="submit" className="primary-btn" disabled={savingRec}>
              <Icon name="user" size={14} /> {savingRec ? "Saving..." : "Register Receiver"}
            </button>
          </form>
        )}

        {recMsg && (
          <div className="dispatch-success-banner" style={{ marginTop: "10px" }}>
            <Icon name="checkCircle" size={15} /> {recMsg}
          </div>
        )}

        {recipients.length === 0 ? (
          <div className="recipients-empty-note">
            No Guardians, Parents, or Principals registered yet. Create an account as Guardian / Parent / Principal on the login screen or add one above. (Until then, alerts route to <code>{userContact || senderEmail}</code>.)
          </div>
        ) : (
          <div className="table-wrapper" style={{ marginTop: "12px" }}>
            <table className="custom-table">
              <thead>
                <tr>
                  <th>Role</th>
                  <th>Name</th>
                  <th>Email (Receives Mails)</th>
                  <th>Status</th>
                  {isAdmin && <th>Admin Control</th>}
                </tr>
              </thead>
              <tbody>
                {recipients.map((rec) => (
                  <tr key={rec.id}>
                    <td>
                      <span className={`badge-pill ${rec.role === "principal" ? "badge-amber" : rec.role === "parent" ? "badge-cyan" : "badge-blue"}`}>
                        {rec.role.toUpperCase()}
                      </span>
                    </td>
                    <td>{rec.name || "—"}</td>
                    <td><strong>{rec.email}</strong></td>
                    <td>
                      <span className={`badge-pill ${rec.active ? "badge-green" : "badge-amber"}`}>
                        {rec.active ? "Receiving Alerts" : "Paused"}
                      </span>
                    </td>
                    {isAdmin && (
                      <td style={{ display: "flex", gap: "8px" }}>
                        <button
                          type="button"
                          className="secondary-btn"
                          onClick={() => handleToggleRecipient(rec.id)}
                        >
                          {rec.active ? "Pause" : "Enable"}
                        </button>
                        <button
                          type="button"
                          className="danger-btn"
                          onClick={() => handleDeleteRecipient(rec.id)}
                        >
                          <Icon name="trash" size={13} />
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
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
        </div>
        <span className="count-pill">Showing {filteredLogs.length} receipts</span>
      </div>

      {/* RECEIPTS TABLE */}
      {filteredLogs.length === 0 ? (
        <div className="empty-state-card">
          <Icon name="bell" size={44} className="empty-icon" />
          <h4>No Notification Receipts Yet</h4>
          <p>When high-confidence hazards (≥65%), uploaded video alerts, or reviewed incidents trigger mails, delivery logs appear here in real time.</p>
        </div>
      ) : (
        <div className="table-wrapper">
          <table className="custom-table">
            <thead>
              <tr>
                <th>Receipt ID</th>
                <th>Target Recipient</th>
                <th>Role</th>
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
                    <span className="badge-pill badge-cyan">
                      {(log.recipient_role || "recipient").toUpperCase()}
                    </span>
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
