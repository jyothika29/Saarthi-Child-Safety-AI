import { useEffect, useState, useMemo, useRef } from "react";
import LoginPage from "./LoginPage";
import { Icon, ChildSafetyLogo } from "./components/Icons";
import { soundManager } from "./components/AudioAlerts";
import AnalyticsCharts from "./components/AnalyticsCharts";
import LiveCameraPanel from "./components/LiveCameraPanel";
import AttendanceView from "./components/AttendanceView";
import NotificationAuditView from "./components/NotificationAuditView";
import SystemDiagnosticsView from "./components/SystemDiagnosticsView";
import VideoUploadAnalyzer from "./components/VideoUploadAnalyzer";
import { API_URL, STREAM_URL } from "./config";
import "./App.css";

function App() {
  // Always start from login page on every fresh app launch
  localStorage.removeItem("saraathi_user");
  localStorage.removeItem("saraathi_role");
  const [userContact, setUserContact] = useState("");
  const [userRole, setUserRole] = useState("admin");
  const [userName, setUserName] = useState("");
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const isAdmin = userRole === "admin";
  const [activeTab, setActiveTab] = useState("overview"); // overview, analytics, attendance, notifications, diagnostics
  const [theme, setTheme] = useState(() => localStorage.getItem("saraathi_theme") || "dark");
  const [isMuted, setIsMuted] = useState(() => soundManager.isMuted());
  const [buzzerActive, setBuzzerActive] = useState(false);

  const seenHazardIdsRef = useRef(new Set());
  const buzzerSilencedRef = useRef(false);
  const isLoggedInRef = useRef(isLoggedIn);

  useEffect(() => {
    isLoggedInRef.current = isLoggedIn;
  }, [isLoggedIn]);

  const [events, setEvents] = useState([]);
  const [status, setStatus] = useState("Connecting...");
  const [streamStatus, setStreamStatus] = useState("Checking...");
  const [streamReady, setStreamReady] = useState(false);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [dispatchAlertMsg, setDispatchAlertMsg] = useState("");
  const [currentLocationStr, setCurrentLocationStr] = useState("Detecting GPS...");

  // Grid Controls & Filters
  const [searchTerm, setSearchTerm] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [minConfidence, setMinConfidence] = useState(0);
  const [viewMode, setViewMode] = useState("table"); // 'table' or 'cards'
  const [selectedPhotoUrl, setSelectedPhotoUrl] = useState(null);

  // Apply Theme to document root
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("saraathi_theme", theme);
  }, [theme]);

  function toggleTheme() {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }

  function toggleSound() {
    const nextMuted = !isMuted;
    setIsMuted(nextMuted);
    soundManager.setMuted(nextMuted);
    if (nextMuted) {
      setBuzzerActive(false);
    } else {
      soundManager.unlock();
      soundManager.playSonar();
    }
  }

  function silenceBuzzer() {
    buzzerSilencedRef.current = true;
    setBuzzerActive(false);
    soundManager.stopBuzzer();
  }

  function testBuzzer() {
    if (isMuted) {
      setIsMuted(false);
      soundManager.setMuted(false);
    }
    soundManager.unlock();
    soundManager.playBuzzer("violence_detected");
  }

  // Unlock browser Web Audio on first user interaction so alarms play immediately
  useEffect(() => {
    const handleUnlock = () => soundManager.unlock();
    window.addEventListener("pointerdown", handleUnlock, { once: true });
    window.addEventListener("keydown", handleUnlock, { once: true });
    return () => {
      window.removeEventListener("pointerdown", handleUnlock);
      window.removeEventListener("keydown", handleUnlock);
    };
  }, []);

  // Sync active user session to backend
  useEffect(() => {
    if (userContact) {
      fetch(`${API_URL}/auth/session`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: userContact, role: userRole, full_name: userName }),
      }).catch(() => {});
    }
  }, [userContact, userRole, userName]);

  // Detect and synchronize real device GPS location from browser
  useEffect(() => {
    if ("geolocation" in navigator) {
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          const { latitude, longitude } = pos.coords;
          try {
            const r = await fetch(`${API_URL}/camera/location`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ latitude, longitude }),
            });
            const d = await r.json();
            if (d.geo?.location_str) {
              setCurrentLocationStr(d.geo.location_str);
            }
          } catch (e) {
            console.warn("Could not post live GPS to backend:", e);
          }
        },
        (err) => {
          console.warn("Browser GPS prompt declined:", err.message);
          fetch(`${API_URL}/camera/location`)
            .then((r) => r.json())
            .then((d) => {
              if (d.geo?.location_str) setCurrentLocationStr(d.geo.location_str);
            })
            .catch(() => {});
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
      );
    } else {
      fetch(`${API_URL}/camera/location`)
        .then((r) => r.json())
        .then((d) => {
          if (d.geo?.location_str) setCurrentLocationStr(d.geo.location_str);
        })
        .catch(() => {});
    }
  }, [isLoggedIn]);

  function onLoginSuccess(authData) {
    const rawEmail = typeof authData === "string" ? authData : authData?.email || "";
    const nextRole = (typeof authData === "object" && authData?.role ? authData.role : "admin").toLowerCase();
    const nextName = typeof authData === "object" && authData?.full_name ? authData.full_name : "";
    const cleanEmail = rawEmail.trim().toLowerCase();

    setUserContact(cleanEmail);
    setUserRole(nextRole);
    setUserName(nextName);
    setIsLoggedIn(true);
    setActiveTab("overview");
    setEvents([]);
    seenHazardIdsRef.current.clear();
    buzzerSilencedRef.current = false;
    setBuzzerActive(false);
    soundManager.unlock();
    fetch(`${API_URL}/auth/session`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: cleanEmail, role: nextRole, full_name: nextName }),
    }).catch(() => {});
    setTimeout(fetchEvents, 300);
    soundManager.playResolve();
  }

  async function handleManualReset() {
    if (!confirm("Are you sure you want to reset all detection data and start a clean database session?")) return;
    try {
      await fetch(`${API_URL}/events/reset`, { method: "POST" });
      setEvents([]);
      seenHazardIdsRef.current.clear();
      buzzerSilencedRef.current = false;
      setBuzzerActive(false);
      soundManager.stopBuzzer();
      setDispatchAlertMsg("Database reset successfully. Starting clean session.");
      setTimeout(() => setDispatchAlertMsg(""), 5000);
      soundManager.playResolve();
    } catch (err) {
      alert(`Could not reset database: ${err.message}`);
    }
  }

  async function handleLogout() {
    try {
      await fetch(`${API_URL}/auth/logout`, { method: "POST" });
    } catch {}
    localStorage.removeItem("saraathi_user");
    localStorage.removeItem("saraathi_role");
    seenHazardIdsRef.current.clear();
    buzzerSilencedRef.current = false;
    setBuzzerActive(false);
    soundManager.stopBuzzer();
    setUserContact("");
    setUserRole("admin");
    setUserName("");
    setActiveTab("overview");
    setIsLoggedIn(false);
    setEvents([]);
  }

  async function markAsReviewed(eventId, eventType) {
    if (!userContact) {
      alert("Please log in with your email first.");
      return;
    }

    try {
      const response = await fetch(`${API_URL}/events/${eventId}/review?recipient=${encodeURIComponent(userContact)}`, {
        method: "PATCH",
      });
      if (!response.ok) throw new Error(`Failed to update status: ${response.status}`);

      setEvents((prev) =>
        prev.map((e) => (e.id === eventId ? { ...e, review_status: "reviewed" } : e))
      );

      soundManager.playResolve();
      setDispatchAlertMsg(`Resolution confirmation for ${eventType.replace(/_/g, " ")} dispatched to ${userContact}`);
      setTimeout(() => setDispatchAlertMsg(""), 6000);
    } catch (err) {
      alert(`Could not review event: ${err.message}`);
    }
  }

  // Batch action: Resolve all pending events
  async function resolveAllPending() {
    const pending = events.filter((e) => e.review_status === "pending_review");
    if (pending.length === 0) return;
    if (!confirm(`Resolve all ${pending.length} pending events?`)) return;

    for (const e of pending) {
      try {
        await fetch(`${API_URL}/events/${e.id}/review?recipient=${encodeURIComponent(userContact)}`, {
          method: "PATCH",
        });
      } catch {}
    }
    soundManager.playResolve();
    setDispatchAlertMsg(`All ${pending.length} pending incident(s) resolved and confirmed.`);
    setTimeout(() => setDispatchAlertMsg(""), 6000);
    fetchEvents();
  }

  // Export Events to CSV
  function exportToCSV() {
    if (events.length === 0) {
      alert("No detections available to export.");
      return;
    }
    const headers = ["ID", "Event Type", "Camera", "Confidence", "Timestamp", "Review Status"];
    const rows = filteredEvents.map((e) => [
      e.id,
      e.event_type,
      e.camera_id,
      (Number(e.confidence || 0) * 100).toFixed(1) + "%",
      e.event_timestamp || "",
      e.review_status || "",
    ]);

    const csvContent =
      "data:text/csv;charset=utf-8," +
      [headers.join(","), ...rows.map((r) => r.map((f) => `"${f}"`).join(","))].join("\n");

    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `saraathi_incident_report_${Date.now()}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  }

  async function fetchEvents() {
    setRefreshing(true);
    try {
      const userParam = userContact ? `&user=${encodeURIComponent(userContact)}` : "";
      const response = await fetch(`${API_URL}/events?limit=100${userParam}`);
      if (!response.ok) throw new Error(`API returned ${response.status}`);

      const data = await response.json();
      const newEvents = data.events || [];
      setEvents(newEvents);
      setStatus("Connected");
      setError("");
      setLastUpdated(new Date());

      // Buzzer trigger for Violence, Fire, and Smoke detections (both new auto-resolved & pending)
      const hazardTypes = new Set(["violence_detected", "fire_detected", "smoke_detected"]);
      const hazardEvents = newEvents.filter((e) => hazardTypes.has(e.event_type));
      const newHazard = hazardEvents.find((e) => !seenHazardIdsRef.current.has(e.id));

      for (const e of hazardEvents) {
        seenHazardIdsRef.current.add(e.id);
      }

      const pendingHazard = hazardEvents.find((e) => e.review_status === "pending_review");

      if (isLoggedInRef.current) {
        if (newHazard) {
          buzzerSilencedRef.current = false;
          setBuzzerActive(true);
          soundManager.playBuzzer(newHazard.event_type);
        } else if (pendingHazard && !buzzerSilencedRef.current) {
          setBuzzerActive(true);
          soundManager.playBuzzer(pendingHazard.event_type);
        } else if (!pendingHazard) {
          setBuzzerActive(false);
        }
      }
    } catch (err) {
      setStatus("Disconnected");
      setError(err.message);
    } finally {
      setRefreshing(false);
    }
  }

  async function checkStream() {
    try {
      const response = await fetch(`${STREAM_URL}/stream_health`);
      if (!response.ok) throw new Error("Stream server unavailable");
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

    const eventTimer = setInterval(fetchEvents, 3000);
    const streamTimer = setInterval(checkStream, 3000);
    const autoEscalateTimer = setInterval(() => {
      fetch(`${API_URL}/events/check-auto-escalate`, { method: "POST" }).catch(() => {});
    }, 30000);

    return () => {
      clearInterval(eventTimer);
      clearInterval(streamTimer);
      clearInterval(autoEscalateTimer);
    };
  }, []);

  // Filtered & Searched Events Memo
  const filteredEvents = useMemo(() => {
    return events.filter((e) => {
      // Type Filter
      if (typeFilter !== "all" && e.event_type !== typeFilter) return false;

      // Status Filter
      if (statusFilter === "pending" && e.review_status !== "pending_review") return false;
      if (statusFilter === "resolved" && e.review_status === "pending_review") return false;
      if (statusFilter === "auto" && !e.review_status.startsWith("auto")) return false;

      // Confidence Filter
      if (Number(e.confidence || 0) * 100 < minConfidence) return false;

      // Search Filter
      if (searchTerm.trim()) {
        const term = searchTerm.toLowerCase();
        const matchId = String(e.id).includes(term);
        const matchType = (e.event_type || "").toLowerCase().includes(term);
        const matchCam = (e.camera_id || "").toLowerCase().includes(term);
        const matchStatus = (e.review_status || "").toLowerCase().includes(term);
        if (!matchId && !matchType && !matchCam && !matchStatus) return false;
      }

      return true;
    });
  }, [events, typeFilter, statusFilter, minConfidence, searchTerm]);

  // Metrics
  const averageConfidence = events.length
    ? ((events.reduce((sum, e) => sum + Number(e.confidence || 0), 0) / events.length) * 100).toFixed(1)
    : "0.0";

  const pendingCount = events.filter((e) => e.review_status === "pending_review").length;
  const fireCount = events.filter((e) => e.event_type === "fire_detected").length;
  const smokeCount = events.filter((e) => e.event_type === "smoke_detected").length;
  const violenceCount = events.filter((e) => e.event_type === "violence_detected").length;
  const unknownCount = events.filter((e) => e.event_type === "unknown_person").length;
  const criticalPending = events.filter(
    (e) => e.review_status === "pending_review" && (
      e.event_type === "violence_detected" ||
      e.event_type === "fire_detected" ||
      e.event_type === "smoke_detected" ||
      e.event_type === "unknown_person"
    )
  );

  if (!isLoggedIn) {
    return <LoginPage onLoginSuccess={onLoginSuccess} />;
  }

  return (
    <div className={`sentinel-app-shell theme-${theme}`}>
      {/* TACTICAL HEADER */}
      <header className="sentinel-header">
        <div className="header-brand-block">
          <div className="brand-shield-wrapper">
            <ChildSafetyLogo size={30} />
            <span className="brand-radar-ping" />
          </div>
          <div>
            <div className="brand-super-tag">
              <span>CHILD SAFETY</span> • AI SENTINEL
            </div>
            <h1 className="brand-title">SAARTHI</h1>
          </div>
        </div>

        {/* NAVIGATION TABS */}
        <nav className="header-nav-tabs">
          <button
            className={`nav-tab ${activeTab === "overview" ? "active-nav-tab" : ""}`}
            onClick={() => setActiveTab("overview")}
          >
            <Icon name="video" size={16} /> Mission Control
          </button>
          {isAdmin && (
            <button
              className={`nav-tab ${activeTab === "video_analysis" ? "active-nav-tab" : ""}`}
              onClick={() => setActiveTab("video_analysis")}
            >
              <Icon name="upload" size={16} /> Upload Video
            </button>
          )}
          <button
            className={`nav-tab ${activeTab === "analytics" ? "active-nav-tab" : ""}`}
            onClick={() => setActiveTab("analytics")}
          >
            <Icon name="barChart" size={16} /> Analytics & Trends
          </button>
          <button
            className={`nav-tab ${activeTab === "attendance" ? "active-nav-tab" : ""}`}
            onClick={() => setActiveTab("attendance")}
          >
            <Icon name="users" size={16} /> Child Attendance
          </button>
          <button
            className={`nav-tab ${activeTab === "notifications" ? "active-nav-tab" : ""}`}
            onClick={() => setActiveTab("notifications")}
          >
            <Icon name="bell" size={16} /> Dispatch Audit
          </button>
          {isAdmin && (
            <button
              className={`nav-tab ${activeTab === "diagnostics" ? "active-nav-tab" : ""}`}
              onClick={() => setActiveTab("diagnostics")}
            >
              <Icon name="cpu" size={16} /> Diagnostics
            </button>
          )}
        </nav>

        {/* RIGHT SYSTEM CONTROLS */}
        <div className="header-right-controls">
          {/* Test Buzzer Button */}
          <button
            className="icon-ctrl-btn"
            onClick={testBuzzer}
            title="Test Hazard Buzzer Sound"
          >
            <Icon name="bell" size={17} />
          </button>

          {/* Audio Alert Toggle */}
          <button
            className={`icon-ctrl-btn ${isMuted ? "muted-btn" : ""}`}
            onClick={toggleSound}
            title={isMuted ? "Unmute Audio Radar & Alarms" : "Mute Sound Effects"}
          >
            <Icon name={isMuted ? "volumeX" : "volume2"} size={17} />
          </button>

          {/* Theme Toggle */}
          <button
            className="icon-ctrl-btn"
            onClick={toggleTheme}
            title={theme === "dark" ? "Switch to Light Theme" : "Switch to Tactical Dark Theme"}
          >
            <Icon name={theme === "dark" ? "sun" : "moon"} size={17} />
          </button>

          {/* API Health Pill */}
          <div className="api-status-badge">
            <span className={`status-led ${status === "Connected" ? "led-green" : "led-red"}`} />
            <span>API: {status}</span>
          </div>

          {/* User Account Pill */}
          <div className="operator-profile-pill">
            <div className="operator-avatar">
              <Icon name="user" size={14} />
            </div>
            <span className={`role-header-tag ${isAdmin ? "role-admin-tag" : "role-receiver-tag"}`}>
              {userRole.toUpperCase()}
            </span>
            <span className="operator-name">{userName || userContact}</span>
            {isAdmin && (
              <button className="pill-action-btn" onClick={handleManualReset} title="Clear history and reset session">
                <Icon name="trash" size={13} />
              </button>
            )}
            <button className="pill-action-btn logout-pill-btn" onClick={handleLogout} title="Sign Out">
              <Icon name="logout" size={13} />
            </button>
          </div>
        </div>
      </header>

      {/* ERROR BANNER IF OFFLINE */}
      {error && (
        <div className="sentinel-toast-banner" style={{ background: "rgba(239, 68, 68, 0.15)", borderColor: "var(--accent-red)", color: "var(--accent-red)" }}>
          <Icon name="alertCircle" size={18} />
          <span>Connection Warning: {error}. Check FastAPI backend on port 8000.</span>
        </div>
      )}

      {/* DISPATCH TOAST NOTIFICATION — fixed overlay, always visible */}
      {dispatchAlertMsg && (
        <div className="dispatch-toast-fixed">
          <Icon name="checkCircle" size={18} />
          <span>{dispatchAlertMsg}</span>
        </div>
      )}

      {/* ROLE INFO BANNER FOR GUARDIAN / PARENT / PRINCIPAL */}
      {!isAdmin && (
        <div className="sentinel-toast-banner recipient-role-banner">
          <Icon name="mail" size={17} />
          <span>
            Signed in as <strong>{userRole.toUpperCase()}</strong> ({userContact}) — Automated safety alert emails from <strong>Admin</strong> are routed to your inbox.
          </span>
        </div>
      )}

      {/* CRITICAL SAFETY ALERT BANNER */}
      {criticalPending.length > 0 && (
        <div className="critical-hazard-alarm-banner">
          <div className="alarm-siren-icon">
            <Icon name="alertTriangle" size={26} color="#ffffff" />
          </div>
          <div className="alarm-content">
            <strong>CRITICAL SAFETY EMERGENCY PENDING REVIEW ({criticalPending.length} Incident{criticalPending.length > 1 ? "s" : ""})</strong>
            <p>Immediate child safety intervention required. Multi-channel dispatches (SMS/Email) deployed.</p>
          </div>
          <div style={{ display: "flex", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
            {buzzerActive && !isMuted && (
              <button className="alarm-resolve-btn" onClick={silenceBuzzer} title="Silence emergency buzzer">
                <Icon name="volumeX" size={16} /> Silence Buzzer
              </button>
            )}
            <button className="alarm-resolve-btn" onClick={resolveAllPending}>
              <Icon name="shieldCheck" size={16} /> Acknowledge & Resolve All
            </button>
          </div>
        </div>
      )}

      {/* MAIN CONTENT VIEW CONTROLLER */}
      <main className="sentinel-main-viewport">
        {/* TAB 1: MISSION CONTROL OVERVIEW */}
        {activeTab === "overview" && (
          <div className="overview-tab-content">
            {/* KPI METRIC CARDS ROW */}
            <section className="kpi-metrics-grid">
              <div className="kpi-card">
                <div className="kpi-icon-wrap icon-cyan">
                  <Icon name="activity" size={20} />
                </div>
                <div className="kpi-data">
                  <span className="kpi-label">Total Detections</span>
                  <div className="kpi-value">{events.length}</div>
                  <span className="kpi-sub">Continuous neural audit</span>
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-icon-wrap icon-blue">
                  <Icon name="zap" size={20} />
                </div>
                <div className="kpi-data">
                  <span className="kpi-label">Avg AI Confidence</span>
                  <div className="kpi-value">{averageConfidence}%</div>
                  <span className="kpi-sub">High certainty across models</span>
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-icon-wrap icon-amber">
                  <Icon name="clock" size={20} />
                </div>
                <div className="kpi-data">
                  <span className="kpi-label">Pending Verification</span>
                  <div className="kpi-value" style={{ color: pendingCount > 0 ? "#f59e0b" : "inherit" }}>
                    {pendingCount}
                  </div>
                  <span className="kpi-sub">15m auto-escalation window</span>
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-icon-wrap icon-orange">
                  <Icon name="flame" size={20} />
                </div>
                <div className="kpi-data">
                  <span className="kpi-label">Fire / Smoke Threats</span>
                  <div className="kpi-value">{fireCount} / {smokeCount}</div>
                  <span className="kpi-sub">Optical hazard alarms</span>
                </div>
              </div>

              <div className="kpi-card">
                <div className="kpi-icon-wrap icon-red">
                  <Icon name="violence" size={20} />
                </div>
                <div className="kpi-data">
                  <span className="kpi-label">Violence / Abuse</span>
                  <div className="kpi-value" style={{ color: violenceCount > 0 ? "#ef4444" : "inherit" }}>
                    {violenceCount}
                  </div>
                  <span className="kpi-sub">ConvNeXt physical threat filter</span>
                </div>
              </div>
            </section>

            {/* LIVE CAMERA PANEL WITH TELEMETRY DETAILS */}
            <LiveCameraPanel
              streamReady={streamReady}
              streamStatus={streamStatus}
              checkStream={checkStream}
              currentLocationStr={currentLocationStr}
              STREAM_URL={STREAM_URL}
              events={events}
              userContact={userContact}
              onReviewEvent={markAsReviewed}
            />

            {/* PRO-GRADE DETECTION HISTORY */}
            <section className="detection-log-section">
              <div className="detection-log-header">
                <div>
                  <h2>Real-Time Incident Stream</h2>
                  <p>
                    Live detection audit · Refreshes every 5s
                    {lastUpdated ? ` · Synced ${lastUpdated.toLocaleTimeString()}` : ""}
                  </p>
                </div>

                <div className="detection-header-actions">
                  <button className="secondary-btn" onClick={exportToCSV} title="Export filtered records to CSV">
                    <Icon name="download" size={14} /> Export CSV
                  </button>

                  {pendingCount > 0 && (
                    <button className="primary-btn" onClick={resolveAllPending} title="Batch resolve all pending events">
                      <Icon name="shieldCheck" size={14} /> Resolve All ({pendingCount})
                    </button>
                  )}

                  <button className="secondary-btn" onClick={fetchEvents} disabled={refreshing}>
                    <Icon name="refreshCw" size={14} className={refreshing ? "spin" : ""} />
                    {refreshing ? "Syncing..." : "Refresh"}
                  </button>
                </div>
              </div>

              {/* SEARCH & FILTERS BAR */}
              <div className="incident-filter-bar">
                <div className="search-box">
                  <Icon name="search" size={15} className="search-icon" />
                  <input
                    type="text"
                    placeholder="Search detections (ID, event, camera)..."
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                  />
                </div>

                {/* Event Type Filter Chips */}
                <div className="filter-chip-group">
                  <button
                    className={`filter-chip ${typeFilter === "all" ? "active-chip" : ""}`}
                    onClick={() => setTypeFilter("all")}
                  >
                    All Types
                  </button>
                  <button
                    className={`filter-chip ${typeFilter === "violence_detected" ? "active-chip" : ""}`}
                    onClick={() => setTypeFilter("violence_detected")}
                  >
                    Violence ({violenceCount})
                  </button>
                  <button
                    className={`filter-chip ${typeFilter === "fire_detected" ? "active-chip" : ""}`}
                    onClick={() => setTypeFilter("fire_detected")}
                  >
                    Fire ({fireCount})
                  </button>
                  <button
                    className={`filter-chip ${typeFilter === "smoke_detected" ? "active-chip" : ""}`}
                    onClick={() => setTypeFilter("smoke_detected")}
                  >
                    Smoke ({smokeCount})
                  </button>
                  <button
                    className={`filter-chip ${typeFilter === "unknown_person" ? "active-chip" : ""}`}
                    onClick={() => setTypeFilter("unknown_person")}
                  >
                    Unknown Person ({unknownCount})
                  </button>
                </div>

                {/* Status Chips */}
                <div className="filter-chip-group">
                  <button
                    className={`filter-chip ${statusFilter === "all" ? "active-chip" : ""}`}
                    onClick={() => setStatusFilter("all")}
                  >
                    All Status
                  </button>
                  <button
                    className={`filter-chip ${statusFilter === "pending" ? "active-chip" : ""}`}
                    onClick={() => setStatusFilter("pending")}
                  >
                    Pending ({pendingCount})
                  </button>
                  <button
                    className={`filter-chip ${statusFilter === "resolved" ? "active-chip" : ""}`}
                    onClick={() => setStatusFilter("resolved")}
                  >
                    Resolved
                  </button>
                </div>

                {/* Confidence Slider */}
                <div className="confidence-slider-wrap">
                  <label>Min Conf: {minConfidence}%</label>
                  <input
                    type="range"
                    min="0"
                    max="90"
                    step="5"
                    value={minConfidence}
                    onChange={(e) => setMinConfidence(Number(e.target.value))}
                  />
                </div>

                {/* View Switcher */}
                <div className="view-mode-toggle">
                  <button
                    className={`view-btn ${viewMode === "table" ? "active-view" : ""}`}
                    onClick={() => setViewMode("table")}
                    title="Table View"
                  >
                    <Icon name="grid" size={15} /> Table
                  </button>
                  <button
                    className={`view-btn ${viewMode === "cards" ? "active-view" : ""}`}
                    onClick={() => setViewMode("cards")}
                    title="Cards View"
                  >
                    <Icon name="activity" size={15} /> Cards
                  </button>
                </div>
              </div>

              {/* DETECTION LIST (TABLE OR CARDS) */}
              {filteredEvents.length === 0 ? (
                <div className="empty-state-card">
                  <Icon name="shieldCheck" size={48} className="empty-icon" />
                  <h4>No Incidents Match Filters</h4>
                  <p>All active safety checks clear or no events match your current filter query.</p>
                </div>
              ) : viewMode === "table" ? (
                <div className="table-wrapper">
                  <table className="custom-table">
                    <thead>
                      <tr>
                        <th>ID</th>
                        <th>Safety Event</th>
                        <th>Confidence</th>
                        <th>Camera Source</th>
                        <th>Detection Timestamp</th>
                        <th>Review Status</th>
                        <th>Operator Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredEvents.map((event) => {
                        const isPending = event.review_status === "pending_review";
                        const isAuto = event.review_status?.startsWith("auto");
                        return (
                          <tr key={event.id} className={isPending ? "row-pending" : ""}>
                            <td><code>#{event.id}</code></td>
                            <td>
                              <div className="event-type-badge-cell">
                                <span className={`event-icon-dot dot-${event.event_type}`} />
                                <strong>{event.event_type.replace(/_/g, " ").toUpperCase()}</strong>
                                {event.image_url && (
                                  <button
                                    className="photo-badge-btn"
                                    onClick={() => setSelectedPhotoUrl(event.image_url.startsWith("http") ? event.image_url : `${API_URL}${event.image_url}`)}
                                    title="View captured picture of unknown person"
                                  >
                                    <Icon name="camera" size={12} /> View Photo
                                  </button>
                                )}
                              </div>
                            </td>
                            <td>
                              <div className="conf-bar-cell">
                                <div className="conf-progress-track">
                                  <div
                                    className="conf-progress-fill"
                                    style={{
                                      width: `${(Number(event.confidence || 0) * 100).toFixed(0)}%`,
                                      backgroundColor:
                                        event.confidence >= 0.8
                                          ? "#10b981"
                                          : event.confidence >= 0.65
                                          ? "#06b6d4"
                                          : "#f59e0b",
                                    }}
                                  />
                                </div>
                                <span className="conf-text">
                                  {(Number(event.confidence || 0) * 100).toFixed(1)}%
                                </span>
                              </div>
                            </td>
                            <td><code>{event.camera_id}</code></td>
                            <td>
                              <span className="timestamp-badge">
                                <Icon name="clock" size={12} />{" "}
                                {event.event_timestamp ? new Date(event.event_timestamp).toLocaleString() : "Live"}
                              </span>
                            </td>
                            <td>
                              <span
                                className={`badge-pill ${
                                  isPending
                                    ? "badge-amber"
                                    : isAuto
                                    ? "badge-cyan"
                                    : "badge-green"
                                }`}
                              >
                                {event.review_status === "auto_reviewed" || event.review_status === "auto_resolved"
                                  ? "Auto-Resolved (≥65%)"
                                  : event.review_status === "auto_escalated_and_resolved"
                                  ? "Auto-Escalated (15m)"
                                  : event.review_status === "reviewed"
                                  ? "Reviewed & Resolved"
                                  : "Pending Review"}
                              </span>
                            </td>
                            <td>
                              {isPending ? (
                                <button
                                  className="action-resolve-btn"
                                  onClick={() => markAsReviewed(event.id, event.event_type)}
                                  title="Acknowledge and mark resolved"
                                >
                                  <Icon name="checkCircle" size={13} /> Resolve
                                </button>
                              ) : (
                                <span className="resolved-check-pill">
                                  <Icon name="check" size={13} /> Resolved
                                </span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                /* CARDS VIEW */
                <div className="incident-cards-grid">
                  {filteredEvents.map((event) => {
                    const isPending = event.review_status === "pending_review";
                    return (
                      <div key={event.id} className={`incident-card ${isPending ? "card-hazard-pending" : ""}`}>
                        <div className="incident-card-top">
                          <span className="incident-card-id">#{event.id}</span>
                          <span className={`badge-pill ${isPending ? "badge-amber" : "badge-green"}`}>
                            {isPending ? "Needs Review" : "Resolved"}
                          </span>
                        </div>
                        <h4 className="incident-card-title">
                          {event.event_type.replace(/_/g, " ").toUpperCase()}
                        </h4>
                        {event.image_url && (
                          <div
                            className="incident-card-photo-wrap"
                            onClick={() => setSelectedPhotoUrl(event.image_url.startsWith("http") ? event.image_url : `${API_URL}${event.image_url}`)}
                            title="Click to view full captured picture"
                          >
                            <img
                              src={event.image_url.startsWith("http") ? event.image_url : `${API_URL}${event.image_url}`}
                              alt="Captured evidence"
                              className="incident-card-photo"
                            />
                            <span className="photo-evidence-tag">📷 Captured Photo</span>
                          </div>
                        )}
                        <div className="incident-card-meta">
                          <div>
                            <span>Certainty:</span>
                            <strong>{(Number(event.confidence || 0) * 100).toFixed(1)}%</strong>
                          </div>
                          <div>
                            <span>Camera:</span>
                            <code>{event.camera_id}</code>
                          </div>
                        </div>
                        <div className="incident-card-time">
                          <Icon name="clock" size={12} />{" "}
                          {event.event_timestamp ? new Date(event.event_timestamp).toLocaleTimeString() : "Now"}
                        </div>
                        {isPending && (
                          <button
                            className="primary-btn card-resolve-action"
                            onClick={() => markAsReviewed(event.id, event.event_type)}
                          >
                            <Icon name="checkCircle" size={14} /> Review & Resolve
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        )}

        {/* TAB 1B: UPLOADED VIDEO VIOLENCE ANALYZER (ADMIN) */}
        {activeTab === "video_analysis" && isAdmin && (
          <VideoUploadAnalyzer
            API_URL={API_URL}
            userContact={userContact}
            onEventCreated={(analysisData) => {
              if (analysisData?.event_id) {
                seenHazardIdsRef.current.add(analysisData.event_id);
              }
              fetchEvents();
              if (analysisData?.email_sent && analysisData?.email_recipient) {
                setDispatchAlertMsg(
                  `Violence detected in uploaded video! Alert email sent to ${analysisData.email_recipient}`
                );
                setTimeout(() => setDispatchAlertMsg(""), 6500);
              }
            }}
            onNavigateTab={(tab) => setActiveTab(tab)}
            onPreviewPhoto={(url) => setSelectedPhotoUrl(url)}
          />
        )}

        {/* TAB 2: VISUAL ANALYTICS & TRENDS */}
        {activeTab === "analytics" && (
          <AnalyticsCharts events={events} />
        )}

        {/* TAB 3: CHILD ATTENDANCE & FACE HUB */}
        {activeTab === "attendance" && (
          <AttendanceView API_URL={API_URL} />
        )}

        {/* TAB 4: DISPATCH AUDIT RECEIPTS */}
        {activeTab === "notifications" && (
          <NotificationAuditView API_URL={API_URL} userContact={userContact} userRole={userRole} />
        )}

        {/* TAB 5: AI ENGINE & SYSTEM DIAGNOSTICS (ADMIN) */}
        {activeTab === "diagnostics" && isAdmin && (
          <SystemDiagnosticsView
            API_URL={API_URL}
            STREAM_URL={STREAM_URL}
            userContact={userContact}
            handleManualReset={handleManualReset}
          />
        )}
      </main>

      {/* FOOTER */}
      <footer className="sentinel-footer">
        <div>
          <strong>Saarthi AI Sentinel Platform</strong> · Multi-Model Edge Vision Safety Monitor
        </div>
        <div>
          FastAPI Gateway · PostgreSQL 18 Data Engine · ConvNeXt + YOLOv8 + YuNet
        </div>
      </footer>

      {/* CAPTURED EVIDENCE PHOTO MODAL */}
      {selectedPhotoUrl && (
        <div className="modal-backdrop" onClick={() => setSelectedPhotoUrl(null)}>
          <div className="modal-dialog photo-modal-dialog" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3>Captured Incident Visual Evidence</h3>
              <button className="modal-close-btn" onClick={() => setSelectedPhotoUrl(null)}>✕</button>
            </div>
            <div className="photo-modal-body">
              <img src={selectedPhotoUrl} alt="Captured Unknown Person" className="photo-modal-img" />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
