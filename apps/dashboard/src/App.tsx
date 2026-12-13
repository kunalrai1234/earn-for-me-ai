import React, { useEffect, useState } from "react";
import { apiFetch, getToken, setToken } from "./api";

export const DASHBOARD_PAGES = [
  { id: "overview", label: "1. Executive Overview" },
  { id: "agents", label: "2. AI Agent Control Centre" },
  { id: "environments", label: "3. Execution Environment Manager" },
  { id: "jobs", label: "4. Job Discovery" },
  { id: "proposals", label: "5. Proposal Manager" },
  { id: "messages", label: "6. Client Messages" },
  { id: "accounts", label: "7. Platform Accounts" },
  { id: "profile", label: "8. Profile Management" },
  { id: "portfolio", label: "9. Portfolio Gallery" },
  { id: "skills", label: "10. Skill Development Centre" },
  { id: "active_projects", label: "11. Active Projects" },
  { id: "completed_projects", label: "12. Completed Projects" },
  { id: "qa", label: "13. Quality Reports" },
  { id: "earnings", label: "14. Earnings and Expenses" },
  { id: "approvals", label: "15. Approval Centre" },
  { id: "ai_providers", label: "16. AI Provider Settings" },
  { id: "browser", label: "17. Browser Control" },
  { id: "cloud", label: "18. Cloud Deployment" },
  { id: "notifications", label: "19. Notifications" },
  { id: "audit", label: "20. Security & Audit Logs" },
  { id: "settings", label: "21. Application Settings" }
] as const;

type PageId = (typeof DASHBOARD_PAGES)[number]["id"];

const CONTROL_BUTTONS = [
  { label: "START EARNING", action: "START EARNING", primary: true },
  { label: "PAUSE", action: "PAUSE" },
  { label: "RESUME", action: "RESUME" },
  { label: "STOP", action: "STOP EARNING" },
  { label: "EMERGENCY STOP", action: "EMERGENCY STOP", danger: true },
  { label: "FIND JOBS NOW", action: "FIND JOBS" },
  { label: "DEVELOP NEW SKILLS", action: "DEVELOP NEW SKILLS" },
  { label: "BUILD PORTFOLIO", action: "BUILD NEW PORTFOLIO" },
  { label: "GENERATE REPORT", action: "GENERATE DAILY REPORT" }
];

function FunnelChart({ stages }: { stages: Array<{ stage: string; count: number }> }) {
  const maxVal = Math.max(1, ...stages.map((s) => s.count));
  return (
    <svg width="100%" height={180} role="img" aria-label="Job-to-project conversion funnel">
      {stages.map((item, idx) => {
        const y = idx * 28 + 8;
        const barW = Math.max(4, Math.round((item.count / maxVal) * 240));
        return (
          <g key={item.stage} transform={`translate(0, ${y})`}>
            <text x={0} y={15} fontSize={12} fill="currentColor">
              {item.stage}
            </text>
            <rect x={95} y={3} width={barW} height={18} rx={4} fill="#2563eb" />
            <text x={95 + barW + 8} y={15} fontSize={12} fill="currentColor">
              {item.count}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function EarningsTrendChart({ points }: { points: Array<{ date: string; amount_usd: number }> }) {
  if (!points.length) {
    return <p className="muted">No confirmed payout history recorded yet (zero fabricated data).</p>;
  }
  const maxVal = Math.max(1, ...points.map((p) => p.amount_usd));
  return (
    <svg width="100%" height={120} role="img" aria-label="Confirmed earnings trend">
      {points.map((pt, i) => {
        const barH = Math.max(6, Math.round((pt.amount_usd / maxVal) * 85));
        const x = i * 28 + 8;
        return (
          <g key={`${pt.date}-${i}`}>
            <rect x={x} y={95 - barH} width={18} height={barH} rx={3} fill="#16a34a" />
            <title>{`${pt.date}: $${pt.amount_usd}`}</title>
          </g>
        );
      })}
    </svg>
  );
}

export default function App() {
  const [theme, setTheme] = useState<"light" | "dark">("dark");
  const [authed, setAuthed] = useState<boolean>(Boolean(getToken()));
  const [ownerConfigured, setOwnerConfigured] = useState<boolean>(true);
  const [passcode, setPasscode] = useState("");
  const [deviceName, setDeviceName] = useState("Mobile/Web PWA");
  const [page, setPage] = useState<PageId>("overview");
  const [data, setData] = useState<Record<string, any>>({});
  const [nlCommand, setNlCommand] = useState("");
  const [banner, setBanner] = useState("");
  const [modeChoice, setModeChoice] = useState("FREE_FIRST");

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    apiFetch<{ owner_configured: boolean }>("/api/auth/status")
      .then((res) => setOwnerConfigured(res.owner_configured))
      .catch(() => {});
  }, []);

  const loadPage = async (target: PageId) => {
    if (!getToken()) return;
    const endpointMap: Record<PageId, string> = {
      overview: "/api/dashboard/overview",
      agents: "/api/dashboard/agents",
      environments: "/api/dashboard/environments",
      jobs: "/api/dashboard/jobs",
      proposals: "/api/dashboard/proposals",
      messages: "/api/dashboard/messages",
      accounts: "/api/dashboard/accounts",
      profile: "/api/dashboard/profile",
      portfolio: "/api/dashboard/portfolio",
      skills: "/api/dashboard/skills",
      active_projects: "/api/dashboard/projects?scope=active",
      completed_projects: "/api/dashboard/projects?scope=completed",
      qa: "/api/dashboard/qa",
      earnings: "/api/dashboard/earnings",
      approvals: "/api/approvals",
      ai_providers: "/api/ai-gateway/status",
      browser: "/api/browser/status",
      cloud: "/api/dashboard/cloud",
      notifications: "/api/dashboard/notifications",
      audit: "/api/dashboard/audit",
      settings: "/api/settings"
    };
    try {
      const payload = await apiFetch<Record<string, any>>(endpointMap[target]);
      setData(payload);
    } catch (err) {
      setBanner(String((err as Error).message));
      if (!getToken()) setAuthed(false);
    }
  };

  useEffect(() => {
    if (authed) {
      void loadPage(page);
    }
  }, [authed, page]);

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      if (!ownerConfigured) {
        await apiFetch("/api/auth/setup", {
          method: "POST",
          body: JSON.stringify({ passcode, username: "owner" })
        });
        setOwnerConfigured(true);
      }
      const res = await apiFetch<{ token: string }>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ username: "owner", passcode, device_name: deviceName })
      });
      setToken(res.token);
      setAuthed(true);
      setPasscode("");
      setBanner("Authenticated cleanly.");
    } catch (err) {
      setBanner(String((err as Error).message));
    }
  };

  const triggerAction = async (action: string) => {
    try {
      await apiFetch("/api/control/action", {
        method: "POST",
        body: JSON.stringify({ action })
      });
      setBanner(`Executed: ${action}`);
      await loadPage(page);
    } catch (err) {
      setBanner(String((err as Error).message));
    }
  };

  const submitCommand = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!nlCommand.trim()) return;
    try {
      const res = await apiFetch<{ canonical_command: string }>("/api/commands", {
        method: "POST",
        body: JSON.stringify({ command: nlCommand })
      });
      setBanner(`Command routed -> ${res.canonical_command}`);
      setNlCommand("");
      await loadPage(page);
    } catch (err) {
      setBanner(String((err as Error).message));
    }
  };

  if (!authed) {
    return (
      <main style={{ maxWidth: 420, margin: "64px auto", padding: 16 }}>
        <section className="card">
          <h1>Earn for Me AI</h1>
          <p className="muted">
            {ownerConfigured
              ? "Sign in with your owner passcode to unlock remote & local controls."
              : "First-Time Auth Setup: create a local owner passcode (min 6 chars)."}
          </p>
          {banner && <p style={{ color: "var(--danger)" }}>{banner}</p>}
          <form onSubmit={handleAuthSubmit} style={{ display: "grid", gap: 10 }}>
            <label>
              Passcode
              <input
                type="password"
                value={passcode}
                onChange={(e) => setPasscode(e.target.value)}
                required
                minLength={6}
                style={{ width: "100%", marginTop: 4 }}
              />
            </label>
            <label>
              Device Name
              <input
                type="text"
                value={deviceName}
                onChange={(e) => setDeviceName(e.target.value)}
                style={{ width: "100%", marginTop: 4 }}
              />
            </label>
            <button type="submit" className="btn primary">
              {ownerConfigured ? "Sign In" : "Configure Passcode & Sign In"}
            </button>
          </form>
        </section>
      </main>
    );
  }

  const m = data.metrics || {};

  return (
    <div className="layout">
      <nav className="sidebar" aria-label="Dashboard sections">
        <strong style={{ padding: "4px 8px" }}>Earn for Me AI</strong>
        {DASHBOARD_PAGES.map((p) => (
          <button
            key={p.id}
            type="button"
            className={`nav-btn ${page === p.id ? "active" : ""}`}
            onClick={() => setPage(p.id)}
          >
            {p.label}
          </button>
        ))}
      </nav>

      <main className="main-area">
        <header className="topbar">
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {CONTROL_BUTTONS.map((b) => (
              <button
                key={b.action}
                type="button"
                className={`btn ${b.primary ? "primary" : b.danger ? "danger" : ""}`}
                onClick={() => void triggerAction(b.action)}
              >
                {b.label}
              </button>
            ))}
            <select
              aria-label="Execution Mode"
              value={modeChoice}
              onChange={(e) => setModeChoice(e.target.value)}
            >
              <option value="FREE_FIRST">FREE_FIRST</option>
              <option value="LOCAL_ONLY">LOCAL_ONLY</option>
              <option value="CLOUD_ONLY">CLOUD_ONLY</option>
              <option value="HYBRID">HYBRID</option>
              <option value="MANUAL">MANUAL</option>
            </select>
            <button
              type="button"
              className="btn"
              onClick={async () => {
                await apiFetch("/api/control/mode", {
                  method: "POST",
                  body: JSON.stringify({ mode: modeChoice })
                });
                setBanner(`Switched execution mode -> ${modeChoice}`);
                await loadPage(page);
              }}
            >
              SWITCH EXECUTION MODE
            </button>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="button"
              className="btn"
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
            >
              {theme === "dark" ? "Light Mode" : "Dark Mode"}
            </button>
            <button
              type="button"
              className="btn"
              onClick={async () => {
                await apiFetch("/api/auth/logout", { method: "POST" }).catch(() => {});
                setToken(null);
                setAuthed(false);
              }}
            >
              Sign Out
            </button>
          </div>
        </header>

        <form onSubmit={submitCommand} className="topbar" aria-label="Natural Language Command Centre">
          <input
            type="text"
            value={nlCommand}
            onChange={(e) => setNlCommand(e.target.value)}
            placeholder="Command in English, Hindi or Hinglish (e.g. Mere liye Excel jobs dhundo.)"
            style={{ flex: 1, minWidth: 220 }}
          />
          <button type="submit" className="btn primary">
            Run Command
          </button>
        </form>

        {banner && (
          <div className="card" role="status">
            <strong>Status:</strong> {banner}
          </div>
        )}

        {page === "overview" && (
          <>
            <div className="grid-cards">
              {[
                ["Jobs Discovered Today", m.jobs_discovered_today ?? 0],
                ["Verified Jobs", m.verified_jobs ?? 0],
                ["Suitable Jobs", m.suitable_jobs ?? 0],
                ["Pending Proposals", m.pending_proposals ?? 0],
                ["Submitted Proposals", m.submitted_proposals ?? 0],
                ["Client Responses", m.client_responses ?? 0],
                ["Awarded Projects", m.awarded_projects ?? 0],
                ["Active Projects", m.active_projects ?? 0],
                ["Completed Projects", m.completed_projects ?? 0],
                ["Pending Approvals", m.pending_approvals ?? 0],
                ["Gross Confirmed ($)", m.gross_earnings_usd ?? 0],
                ["Platform Fees ($)", m.platform_fees_usd ?? 0],
                ["AI Expenses ($)", m.ai_expenses_usd ?? 0],
                ["Cloud Expenses ($)", m.cloud_expenses_usd ?? 0],
                ["Net Received ($)", m.net_received_earnings_usd ?? 0]
              ].map(([label, val]) => (
                <div className="card" key={String(label)}>
                  <div className="muted">{label}</div>
                  <div className="metric-val">{String(val)}</div>
                </div>
              ))}
            </div>
            <div className="grid-cards" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
              <section className="card">
                <h2>Conversion Funnel</h2>
                <FunnelChart stages={data.conversion_funnel || []} />
              </section>
              <section className="card">
                <h2>Confirmed Earnings Trend</h2>
                <EarningsTrendChart points={data.earnings_trend || []} />
              </section>
            </div>
          </>
        )}

        {page === "environments" && (
          <section className="card">
            <h2>Execution Environment Manager</h2>
            <p className="muted">
              Active Mode: <span className="badge">{data.execution_mode || "FREE_FIRST"}</span> | Role:{" "}
              <span className="badge">{data.role || "primary"}</span>
            </p>
            <p className="muted">
              Google Colab Environment: <span className="badge">Interactive Notebook (Not always-online worker)</span>
            </p>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Worker ID</th>
                    <th>Environment</th>
                    <th>Arch</th>
                    <th>Status</th>
                    <th>Last Heartbeat</th>
                  </tr>
                </thead>
                <tbody>
                  {(data.workers || []).map((w: Record<string, any>) => (
                    <tr key={w.worker_id}>
                      <td>{w.worker_id}</td>
                      <td>{w.environment}</td>
                      <td>{w.arch}</td>
                      <td>{w.status}</td>
                      <td>{w.last_heartbeat}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {page === "approvals" && (
          <section className="card">
            <h2>Approval Centre</h2>
            {(data.approvals || []).map((a: Record<string, any>) => (
              <div key={a.id} className="card" style={{ marginBottom: 8 }}>
                <strong>
                  #{a.id} {a.action}
                </strong>{" "}
                <span className="badge">{a.status}</span>
                <p className="muted">{a.notes}</p>
                {a.status === "pending" && (
                  <div style={{ display: "flex", gap: 8 }}>
                    <button
                      type="button"
                      className="btn primary"
                      onClick={async () => {
                        await apiFetch(`/api/approvals/${a.id}/decide`, {
                          method: "POST",
                          body: JSON.stringify({ approved: true })
                        });
                        await loadPage("approvals");
                      }}
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      className="btn danger"
                      onClick={async () => {
                        await apiFetch(`/api/approvals/${a.id}/decide`, {
                          method: "POST",
                          body: JSON.stringify({ approved: false })
                        });
                        await loadPage("approvals");
                      }}
                    >
                      Reject
                    </button>
                  </div>
                )}
              </div>
            ))}
          </section>
        )}

        {page === "audit" && (
          <section className="card">
            <h2>Security, Audit Logs & Mobile/Web Devices</h2>
            <h3>Active & Past Sessions</h3>
            {(data.devices || []).map((d: Record<string, any>) => (
              <div key={d.session_id} style={{ display: "flex", justifyContent: "space-between", padding: "6px 0" }}>
                <span>
                  {d.device_name} ({d.session_id}) — {d.revoked ? "Revoked" : "Active"}
                </span>
                {!d.revoked && (
                  <button
                    type="button"
                    className="btn danger"
                    onClick={async () => {
                      await apiFetch(`/api/auth/revoke/${d.session_id}`, { method: "POST" });
                      await loadPage("audit");
                    }}
                  >
                    Revoke Device
                  </button>
                )}
              </div>
            ))}
            <h3>Audit Trail</h3>
            <pre style={{ whiteSpace: "pre-wrap", fontSize: "0.8rem" }}>
              {JSON.stringify((data.audit_logs || []).slice(0, 20), null, 2)}
            </pre>
          </section>
        )}

        {page !== "overview" && page !== "environments" && page !== "approvals" && page !== "audit" && (
          <section className="card">
            <h2>{DASHBOARD_PAGES.find((p) => p.id === page)?.label}</h2>
            <pre style={{ whiteSpace: "pre-wrap", fontSize: "0.82rem" }}>{JSON.stringify(data, null, 2)}</pre>
          </section>
        )}
      </main>
    </div>
  );
}
