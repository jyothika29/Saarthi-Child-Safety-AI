import { useState, useEffect, useRef } from "react";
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
  const [activeSubTab, setActiveSubTab] = useState("attendance");
  const [loading, setLoading] = useState(false);
  const [searchTerm, setSearchTerm] = useState("");
  const [submitMsg, setSubmitMsg] = useState("");

  // Manual Check-in state
  const [manualChildId, setManualChildId] = useState("");
  const [selectedCam, setSelectedCam] = useState("camera_01");

  // Enroll modal
  const [showEnrollModal, setShowEnrollModal] = useState(false);
  const [enrollId, setEnrollId] = useState("");
  const [enrollImageBase64, setEnrollImageBase64] = useState("");
  const [enrolling, setEnrolling] = useState(false);

  // Profile editor modal
  const [editingChild, setEditingChild] = useState(null); // { child_id, photos_count, attended_today }
  const [editPhotos, setEditPhotos] = useState([]);       // [{ filename, url }]
  const [editPhotosLoading, setEditPhotosLoading] = useState(false);
  const [renameValue, setRenameValue] = useState("");
  const [renaming, setRenaming] = useState(false);
  const [addPhotoBase64, setAddPhotoBase64] = useState("");
  const [addingPhoto, setAddingPhoto] = useState(false);
  const addPhotoInputRef = useRef(null);

  // Lightbox for reference photos
  const [lightboxUrl, setLightboxUrl] = useState(null);

  async function fetchAll() {
    setLoading(true);
    try {
      const [respAtt, respKids] = await Promise.all([
        fetch(`${API_URL}/attendance?limit=50`),
        fetch(`${API_URL}/children`),
      ]);
      if (respAtt.ok) setAttendanceList((await respAtt.json()).attendance || []);
      if (respKids.ok) setChildrenList((await respKids.json()).children || []);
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

  // ── Quick manual check-in ───────────────────────────────────────────────
  async function handleRecordAttendance(e) {
    e.preventDefault();
    if (!manualChildId.trim()) return;
    try {
      const resp = await fetch(`${API_URL}/attendance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ child_id: manualChildId.trim(), camera_id: selectedCam }),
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

  // ── Enroll new child ────────────────────────────────────────────────────
  function handlePhotoSelected(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => setEnrollImageBase64(reader.result);
    reader.readAsDataURL(file);
  }

  async function handleEnrollChild(e) {
    e.preventDefault();
    if (!enrollId.trim()) return;
    setEnrolling(true);
    try {
      const resp = await fetch(`${API_URL}/children/enroll`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ child_id: enrollId.trim(), image_base64: enrollImageBase64 || null }),
      });
      const data = await resp.json();
      if (resp.ok) {
        setSubmitMsg(`✓ Enrolled ${data.child_id}! (${data.total_photos} photos)`);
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

  // ── Clear attendance logs ───────────────────────────────────────────────
  async function handleClearAllAttendanceLogs() {
    if (!confirm("Are you sure you want to delete ALL attendance logs?")) return;
    try {
      const resp = await fetch(`${API_URL}/attendance`, { method: "DELETE" });
      if (resp.ok) {
        setSubmitMsg(`✓ ${(await resp.json()).message}`);
        fetchAll();
        setTimeout(() => setSubmitMsg(""), 3500);
      } else {
        alert("Could not clear attendance logs.");
      }
    } catch (err) {
      alert(`Error clearing logs: ${err.message}`);
    }
  }

  // ── Open profile editor ─────────────────────────────────────────────────
  async function openProfileEditor(child) {
    setEditingChild(child);
    setRenameValue(child.child_id);
    setAddPhotoBase64("");
    setEditPhotosLoading(true);
    try {
      const resp = await fetch(`${API_URL}/children/${encodeURIComponent(child.child_id)}/photos`);
      if (resp.ok) {
        setEditPhotos((await resp.json()).photos || []);
      } else {
        setEditPhotos([]);
      }
    } catch {
      setEditPhotos([]);
    } finally {
      setEditPhotosLoading(false);
    }
  }

  function closeProfileEditor() {
    setEditingChild(null);
    setEditPhotos([]);
    setAddPhotoBase64("");
  }

  // ── Rename profile ──────────────────────────────────────────────────────
  async function handleRename(e) {
    e.preventDefault();
    if (!renameValue.trim() || renameValue.trim() === editingChild.child_id) return;
    setRenaming(true);
    try {
      const resp = await fetch(
        `${API_URL}/children/${encodeURIComponent(editingChild.child_id)}/rename`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ new_id: renameValue.trim() }),
        }
      );
      const data = await resp.json();
      if (resp.ok) {
        setSubmitMsg(`✓ Profile renamed to "${data.new_id}"`);
        const updatedChild = { ...editingChild, child_id: data.new_id };
        setEditingChild(updatedChild);
        setTimeout(() => setSubmitMsg(""), 4000);
        fetchAll();
      } else {
        alert(data.detail || "Rename failed");
      }
    } catch (err) {
      alert(`Rename error: ${err.message}`);
    } finally {
      setRenaming(false);
    }
  }

  // ── Delete entire profile ───────────────────────────────────────────────
  async function handleDeleteProfile() {
    if (!confirm(`Permanently delete profile "${editingChild.child_id}" and all ${editingChild.photos_count} reference photos?`)) return;
    try {
      const resp = await fetch(
        `${API_URL}/children/${encodeURIComponent(editingChild.child_id)}`,
        { method: "DELETE" }
      );
      if (resp.ok) {
        setSubmitMsg(`✓ Profile "${editingChild.child_id}" deleted.`);
        closeProfileEditor();
        fetchAll();
        setTimeout(() => setSubmitMsg(""), 4000);
      } else {
        alert((await resp.json()).detail || "Delete failed");
      }
    } catch (err) {
      alert(`Delete error: ${err.message}`);
    }
  }

  // ── Delete a single reference photo ────────────────────────────────────
  async function handleDeletePhoto(filename) {
    if (!confirm(`Delete photo "${filename}" from this profile?`)) return;
    try {
      const resp = await fetch(
        `${API_URL}/children/${encodeURIComponent(editingChild.child_id)}/photos/${encodeURIComponent(filename)}`,
        { method: "DELETE" }
      );
      const data = await resp.json();
      if (resp.ok) {
        setEditPhotos((prev) => prev.filter((p) => p.filename !== filename));
        setEditingChild((prev) => ({ ...prev, photos_count: data.remaining_photos }));
        setSubmitMsg(`✓ Photo deleted. ${data.remaining_photos} remaining.`);
        setTimeout(() => setSubmitMsg(""), 3000);
      } else {
        alert(data.detail || "Could not delete photo");
      }
    } catch (err) {
      alert(`Error: ${err.message}`);
    }
  }

  // ── Add more photos to existing profile ────────────────────────────────
  function handleAddPhotoSelected(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => setAddPhotoBase64(reader.result);
    reader.readAsDataURL(file);
  }

  async function handleAddPhoto(e) {
    e.preventDefault();
    if (!addPhotoBase64) return;
    setAddingPhoto(true);
    try {
      const resp = await fetch(`${API_URL}/children/enroll`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ child_id: editingChild.child_id, image_base64: addPhotoBase64 }),
      });
      const data = await resp.json();
      if (resp.ok) {
        setSubmitMsg(`✓ Photo added! (${data.total_photos} total)`);
        setAddPhotoBase64("");
        if (addPhotoInputRef.current) addPhotoInputRef.current.value = "";
        // Refresh photo list
        const r2 = await fetch(`${API_URL}/children/${encodeURIComponent(editingChild.child_id)}/photos`);
        if (r2.ok) setEditPhotos((await r2.json()).photos || []);
        setEditingChild((prev) => ({ ...prev, photos_count: data.total_photos }));
        fetchAll();
        setTimeout(() => setSubmitMsg(""), 4000);
      } else {
        alert(data.detail || "Could not add photo");
      }
    } catch (err) {
      alert(`Error adding photo: ${err.message}`);
    } finally {
      setAddingPhoto(false);
    }
  }

  // ── Derived state ───────────────────────────────────────────────────────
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
      {/* HEADER */}
      <div className="tab-view-header">
        <div>
          <h2>Child Attendance &amp; Face Detection Engine</h2>
          <p>Real-Time Biometric Facial Recognition via OpenCV YuNet &amp; SFace (Cosine Similarity &gt;= 0.363)</p>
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

      {/* STAT CARDS */}
      <div className="attendance-stat-row">
        <div className="attendance-stat-box">
          <div className="stat-icon-wrap icon-blue"><Icon name="users" size={24} /></div>
          <div>
            <h3>{totalEnrolled}</h3>
            <p>Enrolled Child Profiles</p>
          </div>
        </div>
        <div className="attendance-stat-box">
          <div className="stat-icon-wrap icon-green"><Icon name="shieldCheck" size={24} /></div>
          <div>
            <h3>{attendedCount} / {totalEnrolled}</h3>
            <p>Checked-In Today ({attendanceRate}%)</p>
          </div>
        </div>
        <div className="attendance-stat-box">
          <div className="stat-icon-wrap icon-cyan"><Icon name="activity" size={24} /></div>
          <div>
            <h3>{attendanceList.length}</h3>
            <p>Total Check-In Logs</p>
          </div>
        </div>
      </div>

      {/* SUB-TABS */}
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
            <button className="danger-btn btn-sm" onClick={handleClearAllAttendanceLogs} title="Delete all attendance logs">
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

      {/* TAB: ATTENDANCE LOGS */}
      {activeSubTab === "attendance" && (
        <>
          <form onSubmit={handleRecordAttendance} className="quick-checkin-bar">
            <div className="quick-checkin-label"><Icon name="user" size={14} /> Quick Manual Check-In:</div>
            <input
              type="text"
              placeholder="Child ID (e.g. 24EU02042, Aarav)"
              value={manualChildId}
              onChange={(e) => setManualChildId(e.target.value)}
              className="inline-input"
              required
            />
            <select value={selectedCam} onChange={(e) => setSelectedCam(e.target.value)} className="inline-select">
              <option value="camera_01">CAM-01 (Play Area)</option>
              <option value="camera_02">CAM-02 (Classroom)</option>
              <option value="camera_03">CAM-03 (Gate)</option>
            </select>
            <button type="submit" className="primary-btn">Record Attendance</button>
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
                          <div className="child-avatar"><Icon name="user" size={14} /></div>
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

      {/* TAB: ENROLLED PROFILES DIRECTORY */}
      {activeSubTab === "directory" && (
        <div className="children-directory-grid">
          {filteredChildren.length === 0 ? (
            <div className="empty-state-card">
              <Icon name="user" size={44} className="empty-icon" />
              <h4>No Children Enrolled Yet</h4>
              <p>Click &quot;+ Enroll Child Face&quot; above to register reference photos for child face recognition.</p>
            </div>
          ) : (
            filteredChildren.map((child) => (
              <div key={child.child_id} className="child-profile-card">
                <div className="child-card-header">
                  <div className="child-avatar large-avatar"><Icon name="user" size={20} /></div>
                  <div>
                    <h4 className="child-card-name">{child.child_id}</h4>
                    <span className="child-card-photos">
                      {child.photos_count} Reference Photo{child.photos_count !== 1 ? "s" : ""}
                    </span>
                  </div>
                </div>
                <div className="child-card-status">
                  {child.attended_today ? (
                    <span className="badge-pill badge-green"><Icon name="checkCircle" size={12} /> Present Today</span>
                  ) : (
                    <span className="badge-pill badge-amber"><Icon name="clock" size={12} /> Not Seen Today</span>
                  )}
                </div>
                {/* EDIT BUTTON */}
                <button
                  className="profile-edit-btn"
                  onClick={() => openProfileEditor(child)}
                  title="Edit profile: rename, add/remove photos"
                >
                  <Icon name="edit" size={13} /> Manage Profile
                </button>
              </div>
            ))
          )}
        </div>
      )}

      {/* ── ENROLL CHILD MODAL ─────────────────────────────────────────── */}
      {showEnrollModal && (
        <div className="modal-backdrop">
          <div className="modal-dialog">
            <div className="modal-header">
              <h3>Enroll Authorized Child Face</h3>
              <button className="modal-close-btn" onClick={() => setShowEnrollModal(false)}>✕</button>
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
                <input type="file" accept="image/*" onChange={handlePhotoSelected} className="modal-file-input" />
                <span className="field-hint">Upload a clear front-facing face photo (.jpg, .png)</span>
              </div>
              {enrollImageBase64 && (
                <div className="photo-preview-wrap">
                  <img src={enrollImageBase64} alt="Preview" className="enrolled-photo-preview" />
                  <span>Preview loaded</span>
                </div>
              )}
              <div className="modal-actions">
                <button type="button" className="secondary-btn" onClick={() => setShowEnrollModal(false)}>Cancel</button>
                <button type="submit" className="primary-btn" disabled={enrolling}>
                  {enrolling ? "Enrolling..." : "Enroll Profile"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ── PROFILE EDITOR MODAL ───────────────────────────────────────── */}
      {editingChild && (
        <div className="modal-backdrop">
          <div className="modal-dialog profile-editor-dialog">
            <div className="modal-header">
              <h3>
                <Icon name="user" size={16} /> Manage Profile — <span className="profile-editor-title-id">{editingChild.child_id}</span>
              </h3>
              <button className="modal-close-btn" onClick={closeProfileEditor}>✕</button>
            </div>

            <div className="profile-editor-body">

              {/* ── Rename Section ── */}
              <div className="profile-editor-section">
                <div className="profile-editor-section-label">
                  <Icon name="edit" size={13} /> Rename Profile
                </div>
                <form onSubmit={handleRename} className="profile-rename-row">
                  <input
                    type="text"
                    className="modal-input"
                    value={renameValue}
                    onChange={(e) => setRenameValue(e.target.value)}
                    placeholder="New profile ID"
                    minLength={2}
                    maxLength={50}
                    required
                  />
                  <button
                    type="submit"
                    className="primary-btn"
                    disabled={renaming || renameValue.trim() === editingChild.child_id}
                  >
                    {renaming ? "Saving..." : "Rename"}
                  </button>
                </form>
                <span className="field-hint">Only alphanumeric characters, hyphens and underscores allowed.</span>
              </div>

              {/* ── Add Photo Section ── */}
              <div className="profile-editor-section">
                <div className="profile-editor-section-label">
                  <Icon name="camera" size={13} /> Add Reference Photo
                </div>
                <form onSubmit={handleAddPhoto} className="profile-add-photo-row">
                  <input
                    ref={addPhotoInputRef}
                    type="file"
                    accept="image/*"
                    onChange={handleAddPhotoSelected}
                    className="modal-file-input"
                  />
                  {addPhotoBase64 && (
                    <img src={addPhotoBase64} alt="New photo preview" className="add-photo-mini-preview" />
                  )}
                  <button
                    type="submit"
                    className="primary-btn"
                    disabled={!addPhotoBase64 || addingPhoto}
                  >
                    {addingPhoto ? "Uploading..." : "Add Photo"}
                  </button>
                </form>
                <span className="field-hint">More front-facing photos improve recognition accuracy.</span>
              </div>

              {/* ── Reference Photos Strip ── */}
              <div className="profile-editor-section">
                <div className="profile-editor-section-label">
                  <Icon name="image" size={13} /> Reference Photos ({editPhotos.length})
                </div>

                {editPhotosLoading ? (
                  <div className="profile-photos-loading">
                    <Icon name="refreshCw" size={16} className="spin" /> Loading photos...
                  </div>
                ) : editPhotos.length === 0 ? (
                  <div className="profile-photos-empty">
                    No reference photos enrolled. Add one above to enable face recognition.
                  </div>
                ) : (
                  <div className="profile-photos-strip">
                    {editPhotos.map((photo) => (
                      <div key={photo.filename} className="profile-photo-thumb">
                        <img
                          src={`${API_URL}${photo.url}`}
                          alt={photo.filename}
                          className="profile-photo-img"
                          onClick={() => setLightboxUrl(`${API_URL}${photo.url}`)}
                          title="Click to enlarge"
                        />
                        <div className="profile-photo-name">{photo.filename}</div>
                        <button
                          className="profile-photo-delete-btn"
                          onClick={() => handleDeletePhoto(photo.filename)}
                          title="Delete this photo"
                        >
                          <Icon name="trash" size={11} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* ── Danger Zone ── */}
              <div className="profile-editor-section profile-danger-zone">
                <div className="profile-editor-section-label danger-label">
                  <Icon name="alertTriangle" size={13} /> Danger Zone
                </div>
                <button className="danger-btn" onClick={handleDeleteProfile}>
                  <Icon name="trash" size={14} /> Delete Entire Profile &amp; All Photos
                </button>
                <span className="field-hint" style={{ color: "var(--accent-red)" }}>
                  This permanently removes the profile folder and all attendance logs for this child.
                </span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── PHOTO LIGHTBOX ─────────────────────────────────────────────── */}
      {lightboxUrl && (
        <div className="modal-backdrop" onClick={() => setLightboxUrl(null)}>
          <div className="modal-dialog photo-modal-dialog" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3>Reference Photo</h3>
              <button className="modal-close-btn" onClick={() => setLightboxUrl(null)}>✕</button>
            </div>
            <div className="photo-modal-body">
              <img src={lightboxUrl} alt="Reference face" className="photo-modal-img" />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
