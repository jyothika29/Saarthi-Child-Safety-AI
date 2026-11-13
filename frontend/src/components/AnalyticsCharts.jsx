import { useState } from "react";
import { Icon } from "./Icons";

export default function AnalyticsCharts({ events = [] }) {
  const [hoveredSlice, setHoveredSlice] = useState(null);

  // Group events by type
  const counts = {
    violence_detected: events.filter((e) => e.event_type === "violence_detected").length,
    fire_detected: events.filter((e) => e.event_type === "fire_detected").length,
    smoke_detected: events.filter((e) => e.event_type === "smoke_detected").length,
    unknown_person: events.filter((e) => e.event_type === "unknown_person").length,
    person_detected: events.filter((e) => e.event_type === "person_detected").length,
  };

  const totalDetections = events.length;

  const eventTypesMeta = [
    { key: "violence_detected", label: "Violence / Abuse", color: "#ef4444", icon: "violence", count: counts.violence_detected },
    { key: "fire_detected", label: "Fire Threat", color: "#f97316", icon: "flame", count: counts.fire_detected },
    { key: "smoke_detected", label: "Smoke Hazard", color: "#eab308", icon: "smoke", count: counts.smoke_detected },
    { key: "unknown_person", label: "Unknown Person", color: "#8b5cf6", icon: "alertTriangle", count: counts.unknown_person },
    { key: "person_detected", label: "Identified Persons", color: "#3b82f6", icon: "user", count: counts.person_detected },
  ].filter(item => totalDetections === 0 || item.count > 0);

  // Calculate Donut Segments
  const radius = 64;
  const circumference = 2 * Math.PI * radius;
  let accumulatedOffset = 0;

  const segments = (totalDetections > 0 ? eventTypesMeta : [
    { key: "none", label: "No Activity", color: "#334155", count: 1, percent: 100 }
  ]).map((item) => {
    const percent = totalDetections > 0 ? (item.count / totalDetections) * 100 : 100;
    const strokeDasharray = `${(percent / 100) * circumference} ${circumference}`;
    const strokeDashoffset = -accumulatedOffset;
    accumulatedOffset += (percent / 100) * circumference;

    return {
      ...item,
      percent: percent.toFixed(1),
      strokeDasharray,
      strokeDashoffset,
    };
  });

  // Confidence distribution buckets
  const confidenceBuckets = [
    { label: "<50%", min: 0, max: 0.5, count: 0, color: "#64748b" },
    { label: "50-64%", min: 0.5, max: 0.65, count: 0, color: "#eab308", note: "Escalation Queue" },
    { label: "65-79%", min: 0.65, max: 0.8, count: 0, color: "#3b82f6", note: "Auto-Resolved" },
    { label: "80-89%", min: 0.8, max: 0.9, count: 0, color: "#10b981", note: "High Certainty" },
    { label: "≥90%", min: 0.9, max: 1.01, count: 0, color: "#06b6d4", note: "Max Precision" },
  ];

  events.forEach((e) => {
    const c = Number(e.confidence || 0);
    const bucket = confidenceBuckets.find((b) => c >= b.min && c < b.max);
    if (bucket) bucket.count++;
  });

  const maxBucketCount = Math.max(...confidenceBuckets.map((b) => b.count), 1);

  // Resolution breakdown
  const reviewedCount = events.filter((e) => 
    e.review_status === "reviewed" || 
    e.review_status === "auto_reviewed" || 
    e.review_status === "auto_resolved" ||
    e.review_status === "auto_escalated_and_resolved"
  ).length;

  const autoResolvedCount = events.filter((e) => 
    e.review_status === "auto_reviewed" || 
    e.review_status === "auto_resolved" ||
    e.review_status === "auto_escalated_and_resolved"
  ).length;

  const pendingCount = events.filter((e) => e.review_status === "pending_review").length;
  const resolutionRate = totalDetections > 0 ? ((reviewedCount / totalDetections) * 100).toFixed(1) : "100.0";
  const autoResolutionRate = totalDetections > 0 ? ((autoResolvedCount / totalDetections) * 100).toFixed(1) : "0.0";

  return (
    <div className="analytics-grid">
      {/* DONUT CHART: INCIDENT SPECTRUM */}
      <div className="chart-card">
        <div className="chart-header">
          <div>
            <h3>Threat & Activity Spectrum</h3>
            <p>Categorized distribution of safety detections</p>
          </div>
          <span className="badge-pill">
            <Icon name="barChart" size={14} /> Live Telemetry
          </span>
        </div>

        <div className="donut-chart-container">
          <div className="donut-wrapper">
            <svg viewBox="0 0 160 160" className="donut-svg">
              <circle
                cx="80"
                cy="80"
                r={radius}
                className="donut-bg-ring"
                fill="transparent"
                strokeWidth="16"
              />
              {segments.map((seg) => (
                <circle
                  key={seg.key}
                  cx="80"
                  cy="80"
                  r={radius}
                  fill="transparent"
                  stroke={seg.color}
                  strokeWidth={hoveredSlice === seg.key ? "20" : "16"}
                  strokeDasharray={seg.strokeDasharray}
                  strokeDashoffset={seg.strokeDashoffset}
                  strokeLinecap="round"
                  className="donut-segment"
                  onMouseEnter={() => setHoveredSlice(seg.key)}
                  onMouseLeave={() => setHoveredSlice(null)}
                />
              ))}
            </svg>
            <div className="donut-center-info">
              <span className="donut-total-count">{totalDetections}</span>
              <span className="donut-total-label">Detections</span>
            </div>
          </div>

          <div className="donut-legend">
            {eventTypesMeta.map((item) => (
              <div 
                key={item.key} 
                className={`legend-row ${hoveredSlice === item.key ? "legend-hover" : ""}`}
                onMouseEnter={() => setHoveredSlice(item.key)}
                onMouseLeave={() => setHoveredSlice(null)}
              >
                <div className="legend-indicator" style={{ background: item.color }} />
                <span className="legend-name">{item.label}</span>
                <span className="legend-count">{item.count}</span>
                <span className="legend-pct">
                  {totalDetections > 0 ? ((item.count / totalDetections) * 100).toFixed(0) : 0}%
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* HISTOGRAM: CONFIDENCE BUCKETS */}
      <div className="chart-card">
        <div className="chart-header">
          <div>
            <h3>Confidence Calibration</h3>
            <p>Model assurance vs Hybrid automation threshold (≥65%)</p>
          </div>
          <span className="badge-pill badge-cyan">
            <Icon name="zap" size={14} /> AI Thresholds
          </span>
        </div>

        <div className="histogram-container">
          <div className="histogram-bars">
            {confidenceBuckets.map((bucket) => {
              const heightPct = Math.max((bucket.count / maxBucketCount) * 100, 6);
              return (
                <div key={bucket.label} className="bar-column">
                  <div className="bar-count-tag">{bucket.count}</div>
                  <div className="bar-track">
                    <div
                      className="bar-fill"
                      style={{
                        height: `${heightPct}%`,
                        backgroundColor: bucket.color,
                        boxShadow: bucket.count > 0 ? `0 0 12px ${bucket.color}66` : "none"
                      }}
                    />
                  </div>
                  <span className="bar-label">{bucket.label}</span>
                  {bucket.note && <span className="bar-note">{bucket.note}</span>}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* AUTOMATION EFFICIENCY KPI */}
      <div className="chart-card efficiency-card">
        <div className="chart-header">
          <div>
            <h3>Autonomous Safety Escalation</h3>
            <p>Hybrid automated resolution vs manual verification</p>
          </div>
          <span className="badge-pill badge-green">
            <Icon name="shieldCheck" size={14} /> Policy Active
          </span>
        </div>

        <div className="efficiency-metrics">
          <div className="efficiency-metric-item">
            <div className="metric-top">
              <span>Overall Resolution Rate</span>
              <strong>{resolutionRate}%</strong>
            </div>
            <div className="progress-bar-bg">
              <div 
                className="progress-bar-fill progress-green" 
                style={{ width: `${resolutionRate}%` }} 
              />
            </div>
            <span className="metric-sub">{reviewedCount} resolved out of {totalDetections} events</span>
          </div>

          <div className="efficiency-metric-item">
            <div className="metric-top">
              <span>Auto-Resolved by AI (≥65%)</span>
              <strong>{autoResolutionRate}%</strong>
            </div>
            <div className="progress-bar-bg">
              <div 
                className="progress-bar-fill progress-cyan" 
                style={{ width: `${autoResolutionRate}%` }} 
              />
            </div>
            <span className="metric-sub">Instant zero-touch resolution + email dispatch</span>
          </div>

          <div className="efficiency-metric-item">
            <div className="metric-top">
              <span>Pending Human Review</span>
              <strong style={{ color: pendingCount > 0 ? "#f59e0b" : "#10b981" }}>
                {pendingCount}
              </strong>
            </div>
            <div className="progress-bar-bg">
              <div 
                className="progress-bar-fill progress-amber" 
                style={{ width: `${totalDetections > 0 ? (pendingCount / totalDetections) * 100 : 0}%` }} 
              />
            </div>
            <span className="metric-sub">Auto-escalates to safety officers after 15 min</span>
          </div>
        </div>
      </div>
    </div>
  );
}
