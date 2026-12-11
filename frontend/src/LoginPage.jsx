import { useState } from "react";
import { Icon, ChildSafetyLogo } from "./components/Icons";
import { API_URL } from "./config";
import "./App.css";

const ROLE_OPTIONS = [
  {
    id: "admin",
    label: "Admin",
    badge: "Sender",
    desc: "Sends alert mails & manages system",
  },
  {
    id: "guardian",
    label: "Guardian",
    badge: "Receives Mails",
    desc: "Receives child safety alert mails",
  },
  {
    id: "parent",
    label: "Parent",
    badge: "Receives Mails",
    desc: "Receives child safety alert mails",
  },
  {
    id: "principal",
    label: "Principal",
    badge: "Receives Mails",
    desc: "Receives school safety alert mails",
  },
];

export default function LoginPage({ onLoginSuccess }) {
  const [isRegister, setIsRegister] = useState(false);
  const [role, setRole] = useState("guardian");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [phone, setPhone] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [loading, setLoading] = useState(false);

  function fillDemoCredentials() {
    setIsRegister(false);
    setEmail("jyothikachowdhary07@gmail.com");
    setPassword("");
    setErrorMsg("");
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setErrorMsg("");
    setLoading(true);

    const endpoint = isRegister ? "/auth/register" : "/auth/login";
    const payload = isRegister
      ? { email, password, phone, full_name: fullName, role }
      : { email, password };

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
      const userRole = (data.role || (isRegister ? role : "admin")).toLowerCase();
      const userName = data.full_name || fullName || "";

      localStorage.setItem("saraathi_user", userEmail);
      localStorage.setItem("saraathi_role", userRole);
      onLoginSuccess({ email: userEmail, role: userRole, full_name: userName });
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
            <ChildSafetyLogo size={44} />
          </div>
          <span className="portal-kicker">CHILD SAFETY AI</span>
          <h1>SAARTHI</h1>
          <p className="portal-tagline">
            Admin Alert Dispatch &amp; Guardian / Parent / Principal Access
          </p>
        </div>

        {/* AUTH TABS */}
        <div className="auth-tab-bar">
          <button
            type="button"
            className={`auth-tab ${!isRegister ? "active-auth-tab" : ""}`}
            onClick={() => { setIsRegister(false); setErrorMsg(""); }}
          >
            Login
          </button>
          <button
            type="button"
            className={`auth-tab ${isRegister ? "active-auth-tab" : ""}`}
            onClick={() => { setIsRegister(true); setErrorMsg(""); }}
          >
            Create Account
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
          {isRegister && (
            <>
              <div className="form-field-group">
                <label>SELECT ACCOUNT ROLE</label>
                <div className="role-selector-grid">
                  {ROLE_OPTIONS.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`role-option-card ${role === opt.id ? "role-option-active" : ""}`}
                      onClick={() => setRole(opt.id)}
                    >
                      <div className="role-option-top">
                        <strong>{opt.label}</strong>
                        <span className={`role-mini-badge ${opt.id === "admin" ? "badge-sender" : "badge-receiver"}`}>
                          {opt.badge}
                        </span>
                      </div>
                      <span className="role-option-desc">{opt.desc}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="form-field-group">
                <label>FULL NAME</label>
                <div className="input-with-icon">
                  <Icon name="user" size={16} className="field-icon" />
                  <input
                    type="text"
                    placeholder={`Enter ${role} full name`}
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    required
                  />
                </div>
              </div>
            </>
          )}

          <div className="form-field-group">
            <label>{isRegister ? "EMAIL ADDRESS" : "ACCOUNT EMAIL (ADMIN / GUARDIAN / PARENT / PRINCIPAL)"}</label>
            <div className="input-with-icon">
              <Icon name="mail" size={16} className="field-icon" />
              <input
                type="email"
                placeholder="e.g. principal@school.org"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <span className="field-hint">
              {isRegister
                ? role === "admin"
                  ? "Admin manages monitoring and dispatches alert mails"
                  : `Registered ${role} email will automatically receive safety alert mails`
                : "Sign in with your Admin, Guardian, Parent, or Principal account"}
            </span>
          </div>

          <div className="form-field-group">
            <label>PASSWORD</label>
            <div className="input-with-icon">
              <Icon name="shield" size={16} className="field-icon" />
              <input
                type="password"
                placeholder="Enter password (min 4 characters)"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
          </div>

          {isRegister && (
            <div className="form-field-group">
              <label>PHONE / SMS NUMBER (OPTIONAL)</label>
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
              `Create ${role.charAt(0).toUpperCase() + role.slice(1)} Account`
            ) : (
              "Login"
            )}
          </button>
        </form>

        {/* QUICK FILL ADMIN */}
        <div className="demo-credentials-helper">
          <button type="button" className="demo-fill-btn" onClick={fillDemoCredentials}>
            <Icon name="zap" size={14} color="#00f2fe" /> Fill Admin Email (Jyothika)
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
            <span>Fire &amp; Smoke</span>
          </div>
          <div className="feature-pill">
            <Icon name="users" size={14} color="#3b82f6" />
            <span>Face ID</span>
          </div>
          <div className="feature-pill">
            <Icon name="mail" size={14} color="#10b981" />
            <span>Mail Alerts</span>
          </div>
        </div>
      </div>
    </div>
  );
}
