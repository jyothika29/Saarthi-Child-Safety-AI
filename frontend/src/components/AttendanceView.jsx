import { useState, useEffect } from "react";
import { Icon } from "./Icons";

function format24hTime(isoString) {
  if (!isoString) return "--:--:--";
  const d = new Date(isoString);
  const h = String(d.getHours()).padStart(2, "0");
  const m = String(d.getMinutes()).padStart(2, "0");
  const s = String(d.getSeconds()).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

export default function AttendanceView({ API_URL }) {
  const [attendanceList, setAttendanceList] = useState([]);
  const [childrenList, setChildrenList] = useState([]);
  const [activeSubTab, setActiveSubTab] = useState("attendance"); // 'attendance' or 'directory'
  const [loading, setLoading] = useState(false);
  const [searchTerm, setSearchTerm] = useState("");
  const [submitMsg, setSubmitMsg] = useState("");

  // Manual Check-in state
  const [manualChildId, setManualChildId] = useState("");
  const [selectedCam, setSelectedCam] = useState("camera_01");

  // Enrollment modal state
  const [showEnrollModal, setShowEnrollModal] = useState(false);
  const [enrollId, setEnrollId] = useState("");
  const [enrollImageBase64, setEnrollImageBase64] = useState("");
  const [enrolling, setEnrolling] = useState(false);

  async function fetchAll() {
    setLoading(true);
    try {
      // 1. Fetch Attendance Logs
      const respAtt = await fetch(`${API_URL}/attendance?limit=50`);
      if (respAtt.ok) {
        const data = await respAtt.json();
        setAttendanceList(data.attendance || []);
      }

      // 2. Fetch Enrolled Children
      const respKids = await fetch(`${API_URL}/children`);
      if (respKids.ok) {
        const data = await respKids.json();
        setChildrenList(data.children || []);
      }
    } catch (e) {
      console.warn("Could not load attendance/children:", e);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    fetchAll();
    const timer = setInterval(fetchAll, 6000);
    return () => clearInterval(timer);
  }, []);

  // Quick manual check-in
  async function handleRecordAttendance(e) {
    e.preventDefault();
    if (!manualChildId.trim()) return;

    try {
      const resp = await fetch(`${API_URL}/attendance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          child_id: manualChildId.trim(),
          camera_id: selectedCam,
        }),
      });
      const data = await resp.json();
      if (resp.ok) {
        setSubmitMsg(data.recorded ? `✓ Check-in recorded for ${manualChildId}` : `ℹ ${data.message}`);
        setManualChildId("");
        fetchAll();
        setTimeout(() => setSubmitMsg(""), 4000);
      }
    } catch (err) {
      setSubmitMsg(`Error: ${err.message}`);
    }
  }

  // Handle Photo File selection for face enrollment
  function handlePhotoSelected(e) {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = () => {
      setEnrollImageBase64(reader.result);
    };
    reader.readAsDataURL(file);
  }

  // Submit enrollment
  async function handleEnrollChild(e) {
    e.preventDefault();
    if (!enrollId.trim()) return;

    setEnrolling(true);
    try {
      const resp = await fetch(`${API_URL}/children/enroll`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          child_id: enrollId.trim(),
          image_base64: enrollImageBase64 || null,
        }),
      });
      const data = await resp.json();
      if (resp.ok) {
        setSubmitMsg(`✓ Successfully enrolled ${data.child_id}! (${data.total_photos} photos registered)`);
        setEnrollId("");
        setEnrollImageBase64("");
        setShowEnrollModal(false);
        fetchAll();
        setTimeout(() => setSubmitMsg(""), 5000);
      } else {
        alert(data.detail || "Enrollment failed");
      }
    } catch (err) {
      alert(`Enrollment error: ${err.message}`);
    } finally {
      setEnrolling(false);
    }
  }

  // Clear all attendance logs
  async function handleClearAllAttendanceLogs() {
    if (!confirm("Are you sure you want to delete ALL attendance logs?")) return;
    try {
      const resp = await fetch(`${API_URL}/attendance`, { method: "DELETE" });
      if (resp.ok) {
        const data = await resp.json();
        setSubmitMsg(`✓ ${data.message}`);
        fetchAll();
        setTimeout(() => setSubmitMsg(""), 3500);
      } else {
        alert("Could not clear attendance logs.");
      }
    } catch (err) {
      alert(`Error clearing logs: ${err.message}`);
    }
  }

  const filteredAttendance = attendanceList.filter((item) =>
    item.child_id.toLowerCase().includes(searchTerm.toLowerCase()) ||
    item.camera_id.toLowerCase().includes(searchTerm.toLowerCase())
  );

  const filteredChildren = childrenList.filter((item) =>
    item.child_id.toLowerCase().includes(searchTerm.toLowerCase())
  );

  const totalEnrolled = childrenList.length;
  const attendedCount = childrenList.filter((c) => c.attended_today).length;
  const attendanceRate = totalEnrolled > 0 ? ((attendedCount / totalEnrolled) * 100).toFixed(0) : 0;

  return (
    <div className="attendance-container">
      {/* HEADER SECTION */}
      <div className="tab-view-header">
        <div>
          <h2>Child Attendance & Face Detection Engine</h2>
          <p>Real-Time Biometric Facial Recognition via OpenCV YuNet & SFace (Cosine Similarity &gt;= 0.363)</p>
        </div>
        <div className="header-actions">
          <button className="primary-btn" onClick={() => setShowEnrollModal(true)}>
            <Icon name="user" size={14} /> + Enroll Child Face
          </button>
          <button className="secondary-btn" onClick={fetchAll} disabled={loading}>
            <Icon name="refreshCw" size={14} className={loading ? "spin" : ""} /> Refresh
          </button>
        </div>
      </div>

      {submitMsg && (
        <div className="dispatch-success-banner">
          <Icon name="checkCircle" size={16} /> {submitMsg}
        </div>
      )}

      {/* ATTENDANCE SUMMARY STATS CARDS */}
      <div className="attendance-stat-row">
        <div className="attendance-stat-box">
          <div className="stat-icon-wrap icon-blue">
            <Icon name="users" size={24} />
          </div>
          <div>
            <h3>{totalEnrolled}</h3>
            <p>Enrolled Child Profiles</p>
          </div>
        </div>

        <div className="attendance-stat-box">
          <div className="stat-icon-wrap icon-green">
            <Icon name="shieldCheck" size={24} />
          </div>
          <div>
            <h3>{attendedCount} / {totalEnrolled}</h3>
            <p>Checked-In Today ({attendanceRate}%)</p>
          </div>
        </div>

        <div className="attendance-stat-box">
          <div className="stat-icon-wrap icon-cyan">
            <Icon name="activity" size={24} />
          </div>
          <div>
            <h3>{attendanceList.length}</h3>
            <p>Total Check-In Logs</p>
          </div>
        </div>
      </div>

      {/* SUB-TABS & SEARCH CONTROLS */}
      <div className="table-controls-bar">
        <div className="filter-chips">
          <button
            className={`filter-chip ${activeSubTab === "attendance" ? "active-chip" : ""}`}
            onClick={() => setActiveSubTab("attendance")}
          >
            Today's Attendance Logs ({attendanceList.length})
          </button>
          <button
            className={`filter-chip ${activeSubTab === "directory" ? "active-chip" : ""}`}
            onClick={() => setActiveSubTab("directory")}
          >
            Enrolled Profiles Directory ({childrenList.length})
          </button>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          {activeSubTab === "attendance" && attendanceList.length > 0 && (
            <button
              className="danger-btn btn-sm"
              onClick={handleClearAllAttendanceLogs}
              title="Delete all attendance logs"
            >
              <Icon name="trash" size={13} /> Clear All Logs
            </button>
          )}

          <div className="search-box">
            <Icon name="search" size={15} className="search-icon" />
            <input
              type="text"
              placeholder="Search by Child ID or Name..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
            />
          </div>
        </div>
      </div>

      {/* VIEW 1: TODAY'S ATTENDANCE LOGS */}
      {activeSubTab === "attendance" && (
        <>
          {/* Quick Manual Check-in Form */}
          <form onSubmit={handleRecordAttendance} className="quick-checkin-bar">
            <div className="quick-checkin-label">
              <Icon name="user" size={14} /> Quick Manual Check-In:
            </div>
            <input
              type="text"
              placeholder="Child ID (e.g. 24EU02042, Aarav)"
              value={manualChildId}
              onChange={(e) => setManualChildId(e.target.value)}
              className="inline-input"
              required
            />
            <select
              value={selectedCam}
              onChange={(e) => setSelectedCam(e.target.value)}
              className="inline-select"
            >
              <option value="camera_01">CAM-01 (Play Area)</option>
              <option value="camera_02">CAM-02 (Classroom)</option>
              <option value="camera_03">CAM-03 (Gate)</option>
            </select>
            <button type="submit" className="primary-btn">
              Record Attendance
            </button>
          </form>

          {filteredAttendance.length === 0 ? (
            <div className="empty-state-card">
              <Icon name="users" size={44} className="empty-icon" />
              <h4>No Attendance Records Found</h4>
              <p>When authorized children step in front of the camera, the YuNet and SFace models will automatically verify their identity and log attendance here.</p>
            </div>
          ) : (
            <div className="table-wrapper">
              <table className="custom-table">
                <thead>
                  <tr>
                    <th>Record ID</th>
                    <th>Child Identifier</th>
                    <th>Status</th>
                    <th>Camera Source</th>
                    <th>Date</th>
                    <th>24H Check-In Time</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAttendance.map((rec) => (
                    <tr key={rec.id}>
                      <td><code>#{rec.id}</code></td>
                      <td>
                        <div className="child-id-cell">
                          <div className="child-avatar">
                            <Icon name="user" size={14} />
                          </div>
                          <strong>{rec.child_id}</strong>
                        </div>
                      </td>
                      <td>
                        <span className="badge-pill badge-green">
                          <Icon name="checkCircle" size={12} /> Verified Present
                        </span>
                      </td>
                      <td><code>{rec.camera_id}</code></td>
                      <td>{rec.attendance_date}</td>
                      <td>
                        <span className="timestamp-badge">
                          <Icon name="clock" size={12} /> {format24hTime(rec.check_in)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {/* VIEW 2: ENROLLED CHILDREN DIRECTORY */}
      {activeSubTab === "directory" && (
        <div className="children-directory-grid">
          {filteredChildren.length === 0 ? (
            <div className="empty-state-card">
              <Icon name="user" size={44} className="empty-icon" />
              <h4>No Children Enrolled Yet</h4>
              <p>Click "+ Enroll Child Face" above to register reference photos for child face recognition.</p>
            </div>
          ) : (
            filteredChildren.map((child) => (
              <div key={child.child_id} className="child-profile-card">
                <div className="child-card-header">
                  <div className="child-avatar large-avatar">
                    <Icon name="user" size={20} />
                  </div>
                  <div>
                    <h4 className="child-card-name">{child.child_id}</h4>
                    <span className="child-card-photos">
                      {child.photos_count} Reference Photo{child.photos_count !== 1 ? "s" : ""}
                    </span>
                  </div>
                </div>

                <div className="child-card-status">
                  {child.attended_today ? (
                    <span className="badge-pill badge-green">
                      <Icon name="checkCircle" size={12} /> Present Today
                    </span>
                  ) : (
                    <span className="badge-pill badge-amber">
                      <Icon name="clock" size={12} /> Not Seen Today
                    </span>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* ENROLL CHILD MODAL */}
      {showEnrollModal && (
        <div className="modal-backdrop">
          <div className="modal-dialog">
            <div className="modal-header">
              <h3>Enroll Authorized Child Face</h3>
              <button className="modal-close-btn" onClick={() => setShowEnrollModal(false)}>
                ✕
              </button>
            </div>

            <form onSubmit={handleEnrollChild} className="modal-form">
              <div className="form-field-group">
                <label>CHILD IDENTIFIER / NAME</label>
                <input
                  type="text"
                  placeholder="e.g. child_002 or Aarav"
                  value={enrollId}
                  onChange={(e) => setEnrollId(e.target.value)}
                  required
                  className="modal-input"
                />
                <span className="field-hint">Alphanumeric ID used to tag facial matches</span>
              </div>

              <div className="form-field-group">
                <label>REFERENCE FACE PHOTO (OPTIONAL)</label>
                <input
                  type="file"
                  accept="image/*"
                  onChange={handlePhotoSelected}
                  className="modal-file-input"
                />
                <span className="field-hint">Upload a clear front-facing face photo (.jpg, .png)</span>
              </div>

              {enrollImageBase64 && (
                <div className="photo-preview-wrap">
                  <img src={enrollImageBase64} alt="Preview" className="enrolled-photo-preview" />
                  <span>Preview loaded</span>
                </div>
              )}

              <div className="modal-actions">
                <button type="button" className="secondary-btn" onClick={() => setShowEnrollModal(false)}>
                  Cancel
                </button>
                <button type="submit" className="primary-btn" disabled={enrolling}>
                  {enrolling ? "Enrolling..." : "Enroll Profile"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
