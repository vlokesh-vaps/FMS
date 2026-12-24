import React, { useEffect, useState } from "react";
import {
  Activity,
  Download,
  FileArchive,
  Lock,
  RefreshCw,
  Search,
  ShieldCheck,
  Unlock,
} from "lucide-react";
import { PasswordInput } from "../../components/pdf/PasswordInput";
import { formatBytes } from "../../components/workflow/FileList";
import {
  downloadMonitorExport,
  fetchMonitorLogs,
  fetchMonitorSummary,
  unlockMonitor,
  type MonitorEvent,
  type MonitorSummary,
} from "../../services/pdfApi";

const SESSION_KEY = "paperforge_monitor_token";

export const MonitorWorkspace: React.FC = () => {
  const [token, setToken] = useState<string>(() => sessionStorage.getItem(SESSION_KEY) || "");
  const [password, setPassword] = useState("");
  const [authError, setAuthError] = useState("");
  const [unlocking, setUnlocking] = useState(false);

  const [summary, setSummary] = useState<MonitorSummary | null>(null);
  const [events, setEvents] = useState<MonitorEvent[]>([]);
  const [category, setCategory] = useState("all");
  const [status, setStatus] = useState("all");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");

  const loadData = async (activeToken: string) => {
    setLoading(true);
    setLoadError("");
    try {
      const [sum, evs] = await Promise.all([
        fetchMonitorSummary(activeToken),
        fetchMonitorLogs(activeToken, { category, status, search, limit: 200 }),
      ]);
      setSummary(sum);
      setEvents(evs);
    } catch (err: any) {
      const msg = err?.message || "Failed to load monitoring data";
      if (msg.toLowerCase().includes("auth") || msg.toLowerCase().includes("401")) {
        sessionStorage.removeItem(SESSION_KEY);
        setToken("");
        setAuthError("Monitoring session expired. Please unlock with password.");
      } else {
        setLoadError(msg);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!token) return;
    loadData(token);
  }, [token, category, status]);

  const handleUnlock = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError("");
    setUnlocking(true);
    try {
      const res = await unlockMonitor(password);
      sessionStorage.setItem(SESSION_KEY, res.token);
      setToken(res.token);
      setPassword("");
    } catch (err: any) {
      setAuthError(err?.message || "Invalid monitoring password");
    } finally {
      setUnlocking(false);
    }
  };

  const handleLock = () => {
    sessionStorage.removeItem(SESSION_KEY);
    setToken("");
    setSummary(null);
    setEvents([]);
  };

  const handleExport = async (vaultOnly: boolean) => {
    if (!token) return;
    try {
      const blob = await downloadMonitorExport(token, vaultOnly);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = vaultOnly ? "paperforge-encrypted-vault.zip" : "paperforge-logs-bundle.zip";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: any) {
      setLoadError(err?.message || "Could not export logs");
    }
  };

  if (!token) {
    return (
      <div className="vts-card mx-auto max-w-md p-6 shadow-sm">
        <div className="flex items-center gap-3 border-b-2 border-[#ff9800] pb-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#d6e5f5] text-[#0463c2] dark:bg-[#0d4073] dark:text-sky-300">
            <Lock className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-extrabold uppercase tracking-wide text-[#3a5999] dark:text-white">
              Protected Project Monitor
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              All logs are encrypted at rest inside the <code className="rounded bg-[#ecf0f5] px-1 text-[#0d4073] dark:bg-slate-800 dark:text-slate-200">logs/</code> folder.
            </p>
          </div>
        </div>

        <form onSubmit={handleUnlock} className="mt-5 space-y-4">
          <PasswordInput
            label="Monitoring Password"
            value={password}
            onChange={setPassword}
            placeholder="Enter PAPERFORGE_MONITOR_PASSWORD"
          />
          {authError && (
            <div className="rounded-xl bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
              {authError}
            </div>
          )}
          <button
            type="submit"
            disabled={unlocking || !password}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-[#0463c2] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[#0d4073] disabled:opacity-50"
          >
            <Unlock className="h-4 w-4" />
            {unlocking ? "Verifying…" : "Unlock Monitor"}
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1160px] space-y-5">
      <div className="vts-card flex flex-wrap items-center justify-between gap-3 p-4 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600 dark:bg-emerald-950/70 dark:text-emerald-400">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-bold">Project Monitoring &amp; Encrypted Log Vault</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Folder: <code>{summary?.logs_dir || "logs/"}</code> ·{" "}
              {summary?.vault_encrypted ? "AES/Fernet vault active" : "Log vault active"}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => loadData(token)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
          <button
            type="button"
            onClick={() => handleExport(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            <FileArchive className="h-3.5 w-3.5 text-blue-600" /> Export Encrypted Vault
          </button>
          <button
            type="button"
            onClick={() => handleExport(false)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            <Download className="h-3.5 w-3.5 text-emerald-600" /> Export All Logs
          </button>
          <button
            type="button"
            onClick={handleLock}
            className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-700 dark:bg-slate-800"
          >
            <Lock className="h-3.5 w-3.5" /> Lock
          </button>
        </div>
      </div>

      {loadError && (
        <div className="rounded-xl bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
          {loadError}
        </div>
      )}

      {summary && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <span className="text-[11px] font-semibold uppercase text-slate-400">Logged Events</span>
              <p className="mt-1 text-2xl font-bold">{summary.total_events}</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <span className="text-[11px] font-semibold uppercase text-slate-400">Success Rate</span>
              <p className="mt-1 text-2xl font-bold text-emerald-600">{summary.success_rate}%</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <span className="text-[11px] font-semibold uppercase text-slate-400">Errors / Denied</span>
              <p className="mt-1 text-2xl font-bold text-rose-600">
                {summary.failed_events} / {summary.denied_events}
              </p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <span className="text-[11px] font-semibold uppercase text-slate-400">Avg Latency</span>
              <p className="mt-1 text-2xl font-bold">{summary.avg_duration_ms} ms</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <span className="text-[11px] font-semibold uppercase text-slate-400">Logs Folder Size</span>
              <p className="mt-1 text-2xl font-bold">{formatBytes(summary.total_log_bytes)}</p>
            </div>
          </div>

          <div className="grid gap-4 lg:grid-cols-12">
            <div className="rounded-2xl border border-slate-200 bg-white p-4 lg:col-span-6 dark:border-slate-800 dark:bg-slate-900">
              <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase text-slate-500">
                <Activity className="h-3.5 w-3.5" /> Stored Files in <code>logs/</code>
              </h3>
              <div className="mt-2.5 space-y-1.5 text-xs">
                {summary.log_files.map((lf) => (
                  <div key={lf.name} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-1.5 dark:bg-slate-800/70">
                    <span className="font-mono font-medium">{lf.name}</span>
                    <span className="text-slate-500">{formatBytes(lf.size_bytes)}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-4 lg:col-span-6 dark:border-slate-800 dark:bg-slate-900">
              <h3 className="text-xs font-bold uppercase text-slate-500">Top Operations</h3>
              <div className="mt-2.5 flex flex-wrap gap-2 text-xs">
                {summary.top_actions.map((item) => (
                  <span
                    key={item.action}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 dark:border-slate-700 dark:bg-slate-800"
                  >
                    <strong>{item.action}</strong>: {item.count}
                  </span>
                ))}
              </div>
            </div>
          </div>
        </>
      )}

      {/* Filters & Event Log Table */}
      <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") loadData(token);
              }}
              placeholder="Search action, IP, correlation ID, or error…"
              className="w-full rounded-xl border border-slate-200 bg-slate-50 py-1.5 pl-9 pr-3 text-xs outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-800"
            />
          </div>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
          >
            <option value="all">All Categories</option>
            <option value="pdf_tool">PDF &amp; Office Tools</option>
            <option value="batch_item">Batch Queue Items</option>
            <option value="ai_feature">AI Features</option>
            <option value="http">HTTP Requests</option>
            <option value="security">Security &amp; Auth</option>
          </select>
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
          >
            <option value="all">All Statuses</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
            <option value="error">Error</option>
            <option value="denied">Denied</option>
          </select>
          <button
            type="button"
            onClick={() => loadData(token)}
            className="rounded-xl bg-[#0463c2] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#0d4073]"
          >
            Apply
          </button>
        </div>

        <div className="max-h-[460px] overflow-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 bg-[#0d4073] text-[11px] uppercase text-white">
              <tr>
                <th className="px-3 py-2">Time (UTC)</th>
                <th className="px-3 py-2">Category</th>
                <th className="px-3 py-2">Action</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Duration</th>
                <th className="px-3 py-2">Sizes (In / Out)</th>
                <th className="px-3 py-2">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {events.map((ev) => (
                <tr key={ev.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px] text-slate-500">
                    {ev.timestamp.replace("T", " ").slice(0, 19)}
                  </td>
                  <td className="px-3 py-2 font-medium">{ev.category}</td>
                  <td className="px-3 py-2 font-semibold">{ev.action}</td>
                  <td className="px-3 py-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                        ev.status === "completed"
                          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                          : ev.status === "denied"
                          ? "bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300"
                          : "bg-rose-50 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                      }`}
                    >
                      {ev.status}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-slate-500">
                    {ev.duration_ms !== undefined ? `${ev.duration_ms} ms` : "—"}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-slate-500">
                    {ev.input_bytes !== undefined || ev.output_bytes !== undefined
                      ? `${ev.input_bytes !== undefined ? formatBytes(ev.input_bytes) : "—"} → ${ev.output_bytes !== undefined ? formatBytes(ev.output_bytes) : "—"}`
                      : "—"}
                  </td>
                  <td className="max-w-md px-3 py-2 text-[11px] text-slate-600 dark:text-slate-300">
                    {ev.detail ? (
                      <span className="block break-words">{ev.detail}</span>
                    ) : ev.metadata ? (
                      <div className="space-y-0.5">
                        {ev.metadata.quality_report && (
                          <span className="inline-flex rounded bg-[#d6e5f5] px-1.5 py-0.5 font-semibold text-[#0463c2] dark:bg-[#0d4073] dark:text-sky-200">
                            QA: {ev.metadata.quality_report.quality_score}/100 ({ev.metadata.quality_report.status}) · Recall {Math.round((ev.metadata.quality_report.text_recall || 0) * 100)}% · Pages {ev.metadata.quality_report.source_pages}→{ev.metadata.quality_report.output_pages}
                          </span>
                        )}
                        <span className="block truncate font-mono text-[10px] text-slate-500" title={JSON.stringify(ev.metadata)}>
                          {ev.metadata.engine_used ? `engine=${ev.metadata.engine_used} ` : ""}
                          {ev.metadata.ai_provider ? `ai=${ev.metadata.ai_provider} ` : ""}
                          {ev.metadata.tables_repaired !== undefined ? `tables=${ev.metadata.tables_repaired} ` : ""}
                          {ev.metadata.pdfa_level ? `pdfa=${ev.metadata.pdfa_level} ` : ""}
                          {!ev.metadata.engine_used && !ev.metadata.quality_report && JSON.stringify(ev.metadata).slice(0, 120)}
                        </span>
                      </div>
                    ) : ev.http_status ? (
                      `HTTP ${ev.http_status}`
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
              {events.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-3 py-6 text-center text-slate-400">
                    No matching events recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
