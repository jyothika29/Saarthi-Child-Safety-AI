import { useState, useRef, useEffect } from "react";
import { Icon } from "./Icons";
import { soundManager } from "./AudioAlerts";

function formatFileSize(bytes) {
  if (!bytes) return "0 KB";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function VideoUploadAnalyzer({
  API_URL,
  userContact,
  onEventCreated,
  onNavigateTab,
  onPreviewPhoto,
}) {
  const [selectedFile, setSelectedFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState(null);
  const [isDragging, setIsDragging] = useState(false);

  const [recipientEmail, setRecipientEmail] = useState(userContact || "");
  const [cameraTag, setCameraTag] = useState("uploaded_video");
  const [thresholdPct, setThresholdPct] = useState(54);

  const [analyzing, setAnalyzing] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [result, setResult] = useState(null);

  const fileInputRef = useRef(null);

  useEffect(() => {
    if (userContact && !recipientEmail) {
      setRecipientEmail(userContact);
    }
  }, [userContact]);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  function handleSelectFile(file) {
    if (!file) return;
    setErrorMsg("");
    setResult(null);

    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setSelectedFile(file);
    setPreviewUrl(URL.createObjectURL(file));
  }

  function handleFileInputChange(e) {
    const file = e.target.files?.[0];
    if (file) handleSelectFile(file);
  }

  function handleDrop(e) {
    e.preventDefault();
    setIsDragging(false);
    const file = e.dataTransfer?.files?.[0];
    if (file) handleSelectFile(file);
  }

  function clearSelection() {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setSelectedFile(null);
    setPreviewUrl(null);
    setResult(null);
    setErrorMsg("");
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  async function handleAnalyzeVideo(e) {
    e.preventDefault();
    if (!selectedFile) {
      setErrorMsg("Please select or drop a video file first.");
      return;
    }

    setAnalyzing(true);
    setErrorMsg("");
    setResult(null);

    try {
      const formData = new FormData();
      formData.append("file", selectedFile);
      if (recipientEmail.trim()) {
        formData.append("recipient", recipientEmail.trim());
      }
      if (cameraTag.trim()) {
        formData.append("camera_id", cameraTag.trim());
      }
      formData.append("threshold", String((thresholdPct / 100).toFixed(2)));

      const resp = await fetch(`${API_URL}/videos/analyze`, {
        method: "POST",
        body: formData,
      });

      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Server returned ${resp.status}`);
      }

      setResult(data);

      if (data.violence_detected) {
        soundManager.playBuzzer("violence_detected");
        if (onEventCreated) onEventCreated(data);
      } else {
        soundManager.playResolve();
      }
    } catch (err) {
      setErrorMsg(err.message || "Failed to analyze uploaded video.");
    } finally {
      setAnalyzing(false);
    }
  }

  const snapshotFullUrl = result?.snapshot_url
    ? result.snapshot_url.startsWith("http")
      ? result.snapshot_url
      : `${API_URL}${result.snapshot_url}`
    : null;

  return (
    <div className="video-upload-container">
      {/* HEADER */}
      <div className="tab-view-header">
        <div>
          <h2>Abnormal Activity &amp; Video Violence Scanner</h2>
          <p>
            Upload recorded footage (e.g. children fighting or physical altercation) to detect
            violence with ResNet18 + LSTM and automatically dispatch an alert email
          </p>
        </div>
        <div className="header-actions">
          <span className="badge-pill badge-cyan">
            <Icon name="cpu" size={14} /> ResNet18 + Spatio-Temporal LSTM
          </span>
        </div>
      </div>

      {/* MAIN TWO-COLUMN WORKSPACE */}
      <div className="video-analyzer-grid">
        {/* LEFT COLUMN: UPLOAD & CONFIG */}
        <form className="video-upload-card" onSubmit={handleAnalyzeVideo}>
          <div className="card-section-title">
            <Icon name="upload" size={18} color="var(--accent-cyan)" />
            <h3>1. Upload Activity Video</h3>
          </div>

          <div
            className={`video-dropzone ${isDragging ? "dropzone-active" : ""} ${selectedFile ? "dropzone-has-file" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            onClick={() => !selectedFile && fileInputRef.current?.click()}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept="video/*,.avi,.mp4,.mov,.mkv,.webm"
              style={{ display: "none" }}
              onChange={handleFileInputChange}
            />

            {!selectedFile ? (
              <div className="dropzone-empty-state">
                <div className="dropzone-icon-ring">
                  <Icon name="film" size={32} color="var(--accent-cyan)" />
                </div>
                <h4>Drop abnormal activity video here</h4>
                <p>or click to browse · MP4, AVI, MOV, MKV, WEBM (max 200 MB)</p>
                <button
                  type="button"
                  className="secondary-btn"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    fileInputRef.current?.click();
                  }}
                >
                  <Icon name="upload" size={14} /> Choose Video File
                </button>
              </div>
            ) : (
              <div className="selected-video-preview-box">
                {previewUrl && (
                  <video
                    src={previewUrl}
                    controls
                    className="uploaded-video-player"
                  />
                )}
                <div className="selected-file-bar">
                  <div className="selected-file-meta">
                    <Icon name="film" size={16} color="var(--accent-cyan)" />
                    <div>
                      <strong>{selectedFile.name}</strong>
                      <span>{formatFileSize(selectedFile.size)}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="secondary-btn"
                    onClick={clearSelection}
                    disabled={analyzing}
                  >
                    <Icon name="trash" size={13} /> Change
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* SETTINGS */}
          <div className="video-config-grid">
            <div className="video-field-group">
              <label>
                <Icon name="mail" size={13} /> Extra Alert Email (Optional)
              </label>
              <input
                type="email"
                placeholder="All registered Guardians/Parents/Principals + optional email"
                value={recipientEmail}
                onChange={(e) => setRecipientEmail(e.target.value)}
                disabled={analyzing}
              />
              <span className="video-field-hint">
                Admin sends alert mails &amp; snapshot to all registered Guardians, Parents &amp; Principals (plus this email)
              </span>
            </div>

            <div className="video-field-group">
              <label>
                <Icon name="camera" size={13} /> Source Label
              </label>
              <input
                type="text"
                placeholder="uploaded_video"
                value={cameraTag}
                onChange={(e) => setCameraTag(e.target.value)}
                disabled={analyzing}
              />
              <span className="video-field-hint">
                Logged as camera/source identifier in Incident Stream
              </span>
            </div>
          </div>

          <div className="video-threshold-row">
            <div className="threshold-label-row">
              <span>Detection Threshold</span>
              <strong>{thresholdPct}% Fight Probability</strong>
            </div>
            <input
              type="range"
              min="30"
              max="85"
              step="1"
              value={thresholdPct}
              onChange={(e) => setThresholdPct(Number(e.target.value))}
              disabled={analyzing}
            />
          </div>

          {errorMsg && (
            <div className="video-error-box">
              <Icon name="alertCircle" size={16} />
              <span>{errorMsg}</span>
            </div>
          )}

          <button
            type="submit"
            className="primary-btn analyze-submit-btn"
            disabled={!selectedFile || analyzing}
          >
            {analyzing ? (
              <>
                <Icon name="refreshCw" size={16} className="spin" />
                Scanning Video Frames for Violence...
              </>
            ) : (
              <>
                <Icon name="zap" size={16} />
                Analyze Video &amp; Auto-Send Alert Mail
              </>
            )}
          </button>
        </form>

        {/* RIGHT COLUMN: ANALYSIS RESULT & TIMELINE */}
        <div className="video-results-card">
          <div className="card-section-title">
            <Icon name="activity" size={18} color="var(--accent-cyan)" />
            <h3>2. Violence Detection &amp; Alert Report</h3>
          </div>

          {!result && !analyzing && (
            <div className="video-result-placeholder">
              <Icon name="shield" size={48} className="empty-icon" />
              <h4>Awaiting Video Analysis</h4>
              <p>
                Upload a clip showing children playing or fighting. The AI model evaluates
                16-frame spatio-temporal sequences across the entire video, flags any
                violent segments, saves an evidence snapshot, and emails the report.
              </p>
            </div>
          )}

          {analyzing && (
            <div className="video-result-placeholder">
              <div className="standby-radar">
                <div className="radar-sweep" />
                <Icon name="cpu" size={36} className="standby-icon" />
              </div>
              <h4>Running Spatio-Temporal Neural Scan...</h4>
              <p>
                Extracting 16-frame sliding windows, computing motion energy, and running
                ResNet18 + LSTM classification.
              </p>
            </div>
          )}

          {result && (
            <div className="video-analysis-output">
              {/* VERDICT BANNER */}
              <div
                className={`verdict-banner ${
                  result.violence_detected ? "verdict-danger" : "verdict-safe"
                }`}
              >
                <div className="verdict-icon-wrap">
                  <Icon
                    name={result.violence_detected ? "alertTriangle" : "shieldCheck"}
                    size={26}
                  />
                </div>
                <div className="verdict-text">
                  <strong>
                    {result.violence_detected
                      ? "ABNORMAL ACTIVITY / VIOLENCE DETECTED"
                      : "NORMAL ACTIVITY — NO VIOLENCE DETECTED"}
                  </strong>
                  <p>
                    {result.violence_detected
                      ? `Peak smoothed fight confidence ${(result.peak_confidence * 100).toFixed(1)}% exceeded the ${(result.threshold * 100).toFixed(0)}% threshold (${result.max_consecutive_violent_windows} consecutive violent segments; required ${result.persistence_required}).`
                      : `Peak smoothed fight confidence ${(result.peak_confidence * 100).toFixed(1)}% / sustained sequence (${result.max_consecutive_violent_windows || 0}/${result.persistence_required} consecutive windows) did not meet violence criteria across ${result.windows_analyzed} analyzed segments.`}
                  </p>
                </div>
              </div>

              {/* EMAIL DISPATCH STATUS CARD */}
              <div
                className={`email-dispatch-box ${
                  result.violence_detected
                    ? result.email_sent
                      ? "dispatch-ok"
                      : "dispatch-warn"
                    : "dispatch-idle"
                }`}
              >
                <Icon name="mail" size={18} />
                <div className="email-dispatch-info">
                  {result.violence_detected ? (
                    result.email_sent ? (
                      <>
                        <strong>Alert Email Dispatched Automatically</strong>
                        <span>
                          Sent violence alert + evidence snapshot to{" "}
                          <code>{result.email_recipient}</code> ({result.email_status})
                        </span>
                      </>
                    ) : (
                      <>
                        <strong>Email Dispatch Issue ({result.email_status})</strong>
                        <span>
                          Violence was logged (#{result.event_id}), but email to{" "}
                          <code>{result.email_recipient || "recipient"}</code> failed or
                          SMTP is unreachable.
                        </span>
                      </>
                    )
                  ) : (
                    <>
                      <strong>No Alert Email Sent</strong>
                      <span>Video classified as safe / normal activity.</span>
                    </>
                  )}
                </div>
                {result.violence_detected && (
                  <button
                    type="button"
                    className="secondary-btn"
                    onClick={() => onNavigateTab && onNavigateTab("notifications")}
                  >
                    Audit Log
                  </button>
                )}
              </div>

              {/* KPI SUMMARY */}
              <div className="video-metrics-mini-grid">
                <div className="mini-metric-box">
                  <span>Peak Fight Prob</span>
                  <strong
                    style={{
                      color: result.violence_detected
                        ? "var(--accent-red)"
                        : "var(--accent-green)",
                    }}
                  >
                    {(result.peak_confidence * 100).toFixed(1)}%
                  </strong>
                </div>
                <div className="mini-metric-box">
                  <span>Avg Fight Prob</span>
                  <strong>{(result.average_confidence * 100).toFixed(1)}%</strong>
                </div>
                <div className="mini-metric-box">
                  <span>Flagged Windows</span>
                  <strong>
                    {result.violent_windows_count} / {result.windows_analyzed}
                  </strong>
                </div>
                <div className="mini-metric-box">
                  <span>Duration / FPS</span>
                  <strong>
                    {result.duration_seconds}s · {result.fps} fps
                  </strong>
                </div>
              </div>

              {/* EVIDENCE SNAPSHOT */}
              {snapshotFullUrl && (
                <div className="video-snapshot-card">
                  <div className="snapshot-header-row">
                    <span>
                      <Icon name="camera" size={14} /> Captured Peak-Violence Evidence Frame
                    </span>
                    <button
                      type="button"
                      className="photo-badge-btn"
                      onClick={() => onPreviewPhoto && onPreviewPhoto(snapshotFullUrl)}
                    >
                      <Icon name="maximize" size={12} /> Expand
                    </button>
                  </div>
                  <img
                    src={snapshotFullUrl}
                    alt="Detected violence frame"
                    className="video-evidence-img"
                    onClick={() => onPreviewPhoto && onPreviewPhoto(snapshotFullUrl)}
                  />
                </div>
              )}

              {/* TEMPORAL WINDOW TIMELINE */}
              {result.timeline && result.timeline.length > 0 && (
                <div className="video-timeline-section">
                  <div className="timeline-header-row">
                    <strong>Segment-by-Segment Violence Timeline</strong>
                    <span>
                      Threshold: {(result.threshold * 100).toFixed(0)}% · Device:{" "}
                      {result.device?.toUpperCase()}
                    </span>
                  </div>
                  <div className="timeline-bars-list">
                    {result.timeline.map((win) => {
                      const pct = Math.round(win.fight_probability * 100);
                      return (
                        <div key={win.window_index} className="timeline-bar-row">
                          <span className="timeline-time-label">
                            {win.start_time_sec.toFixed(1)}s–{win.end_time_sec.toFixed(1)}s
                          </span>
                          <div className="timeline-track">
                            <div
                              className="timeline-fill"
                              style={{
                                width: `${Math.max(3, pct)}%`,
                                background: win.violent
                                  ? "var(--accent-red)"
                                  : pct >= 45
                                  ? "var(--accent-amber)"
                                  : "var(--accent-green)",
                              }}
                            />
                            <div
                              className="timeline-threshold-marker"
                              style={{ left: `${result.threshold * 100}%` }}
                              title={`Threshold ${(result.threshold * 100).toFixed(0)}%`}
                            />
                          </div>
                          <span
                            className={`timeline-pct-label ${
                              win.violent ? "pct-danger" : ""
                            }`}
                          >
                            {pct}%
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {result.event_id && (
                <div className="video-footer-actions">
                  <button
                    type="button"
                    className="secondary-btn"
                    onClick={() => onNavigateTab && onNavigateTab("overview")}
                  >
                    <Icon name="activity" size={14} /> View Event #{result.event_id} in Mission Control
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
