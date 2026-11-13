import { useState } from "react";
import { Icon } from "./components/Icons";
import "./App.css";

const API_URL = "http://127.0.0.1:8000";

export default function LoginPage({ onLoginSuccess }) {
  const [isRegister, setIsRegister] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [phone, setPhone] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [loading, setLoading] = useState(false);

  function fillDemoCredentials() {
    setEmail("admin@saraathi.ai");
    setPassword("saraathi2026");
    if (isRegister) setPhone("+919876543210");
    setErrorMsg("");
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setErrorMsg("");
    setLoading(true);

    const endpoint = isRegister ? "/auth/register" : "/auth/login";
    const payload = isRegister ? { email, password, phone } : { email, password };

    try {
      const resp = await fetch(`${API_URL}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = await resp.json();

      if (!resp.ok) {
        throw new Error(data.detail || "Authentication failed. Please verify credentials.");
      }

      const userEmail = (data.email || email).trim().toLowerCase();
      localStorage.setItem("saraathi_user", userEmail);
      onLoginSuccess(userEmail);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-portal-wrapper">
      {/* BACKGROUND GLOW ELEMENTS */}
      <div className="portal-glow portal-glow-1" />
      <div className="portal-glow portal-glow-2" />

      <div className="login-glass-card">
        {/* BRANDING HEADER */}
        <div className="portal-branding">
          <div className="portal-shield-icon">
            <Icon name="shieldCheck" size={40} color="#00f2fe" />
          </div>
          <span className="portal-kicker">AUTONOMOUS CHILD SAFETY AI</span>
          <h1>Saarthi Sentinel</h1>
          <p className="portal-tagline">
            Multi-Model Vision AI Incident Command & Real-Time Monitoring
          </p>
        </div>

        {/* AUTH TABS */}
        <div className="auth-tab-bar">
          <button
            type="button"
            className={`auth-tab ${!isRegister ? "active-auth-tab" : ""}`}
            onClick={() => { setIsRegister(false); setErrorMsg(""); }}
          >
            Operator Sign In
          </button>
          <button
            type="button"
            className={`auth-tab ${isRegister ? "active-auth-tab" : ""}`}
            onClick={() => { setIsRegister(true); setErrorMsg(""); }}
          >
            Register Guardian Device
          </button>
        </div>

        {errorMsg && (
          <div className="portal-error-badge">
            <Icon name="alertCircle" size={16} />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* AUTH FORM */}
        <form onSubmit={handleSubmit} className="portal-form">
          <div className="form-field-group">
            <label>GUARDIAN / OPERATOR EMAIL</label>
            <div className="input-with-icon">
              <Icon name="user" size={16} className="field-icon" />
              <input
                type="email"
                placeholder="e.g. parent@school.org"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <span className="field-hint">
              Target destination for automated hazard dispatch notifications
            </span>
          </div>

          <div className="form-field-group">
            <label>COMMAND ACCESS PASSWORD</label>
            <div className="input-with-icon">
              <Icon name="shield" size={16} className="field-icon" />
              <input
                type="password"
                placeholder="Enter password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
          </div>

          {isRegister && (
            <div className="form-field-group">
              <label>SMS DISPATCH NUMBER (OPTIONAL)</label>
              <div className="input-with-icon">
                <Icon name="bell" size={16} className="field-icon" />
                <input
                  type="tel"
                  placeholder="+91..."
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                />
              </div>
            </div>
          )}

          <button type="submit" className="portal-submit-btn" disabled={loading}>
            {loading ? (
              <span className="btn-loading">
                <Icon name="refreshCw" size={16} className="spin" /> Authenticating...
              </span>
            ) : isRegister ? (
              "Deploy & Register Account"
            ) : (
              "Enter Sentinel Dashboard"
            )}
          </button>
        </form>

        {/* QUICK FILL DEMO */}
        <div className="demo-credentials-helper">
          <button type="button" className="demo-fill-btn" onClick={fillDemoCredentials}>
            <Icon name="zap" size={14} color="#00f2fe" /> Quick Fill Demo Credentials
          </button>
        </div>

        {/* FEATURE HIGHLIGHT PILLS */}
        <div className="portal-features-grid">
          <div className="feature-pill">
            <Icon name="violence" size={14} color="#ef4444" />
            <span>Violence AI</span>
          </div>
          <div className="feature-pill">
            <Icon name="flame" size={14} color="#f97316" />
            <span>Fire & Smoke</span>
          </div>
          <div className="feature-pill">
            <Icon name="users" size={14} color="#3b82f6" />
            <span>Face ID</span>
          </div>
          <div className="feature-pill">
            <Icon name="bell" size={14} color="#10b981" />
            <span>Auto Dispatch</span>
          </div>
        </div>
      </div>
    </div>
  );
}
