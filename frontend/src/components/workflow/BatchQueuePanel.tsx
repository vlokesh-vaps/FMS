import React, { useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Eye,
  FileArchive,
  Loader2,
  RefreshCw,
  RotateCcw,
  Sparkles,
  XCircle,
} from "lucide-react";
import type { BatchItemStatus, BatchStatus } from "../../services/pdfApi";

interface BatchQueuePanelProps {
  batch: BatchStatus;
  busy?: boolean;
  onRetry: (taskId?: string) => void;
  onCancel: (taskId?: string) => void;
  onPreviewItem: (item: BatchItemStatus) => void;
  previewLoadingTaskId?: string | null;
  onNewBatch: () => void;
  children?: React.ReactNode;
}

function fmtBytes(n: number): string {
  if (!n || n < 0) return "0 B";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function statusPillClass(status: string): string {
  switch (status) {
    case "completed":
      return "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300";
    case "partial":
      return "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300";
    case "processing":
      return "bg-[#d6e5f5] text-[#0463c2] dark:bg-[#0d4073] dark:text-sky-200";
    case "failed":
      return "bg-red-100 text-red-800 dark:bg-red-950/60 dark:text-red-300";
    case "cancelled":
      return "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
    default:
      return "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
  }
}

function formatExpiryTime(value: string | number | null | undefined): string {
  if (!value) return "—";
  const date =
    typeof value === "number"
      ? new Date(value > 1e12 ? value : value * 1000)
      : new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function isPreviewable(item: BatchItemStatus): boolean {
  if (item.status !== "completed") return false;
  const name = (item.result_names?.[0] || "").toLowerCase();
  const mime = (item.result_types?.[0] || "").toLowerCase();
  return (
    name.endsWith(".pdf") ||
    name.endsWith(".docx") ||
    name.endsWith(".xlsx") ||
    name.endsWith(".pptx") ||
    name.endsWith(".zip") ||
    name.endsWith(".txt") ||
    name.endsWith(".csv") ||
    name.endsWith(".md") ||
    name.endsWith(".json") ||
    name.endsWith(".jpg") ||
    name.endsWith(".jpeg") ||
    name.endsWith(".png") ||
    name.endsWith(".webp") ||
    mime.startsWith("image/")
  );
}

export const BatchQueuePanel: React.FC<BatchQueuePanelProps> = ({
  batch,
  busy = false,
  onRetry,
  onCancel,
  onPreviewItem,
  previewLoadingTaskId = null,
  onNewBatch,
  children,
}) => {
  const [copiedLink, setCopiedLink] = useState(false);
  const isTerminal = ["completed", "partial", "failed", "cancelled"].includes(batch.status);
  const expiresLabel = formatExpiryTime(batch.expires_at);

  const handleCopyLink = async () => {
    try {
      const url = new URL(window.location.href);
      url.searchParams.set("batch", batch.batch_id);
      await navigator.clipboard.writeText(url.toString());
      setCopiedLink(true);
      setTimeout(() => setCopiedLink(false), 2000);
    } catch {
      // Clipboard may be restricted in headless contexts
    }
  };

  return (
    <div className="vts-card space-y-5 p-5 shadow-sm" aria-live="polite">
      {/* Batch header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-bold text-[#0d4073] dark:text-slate-100">
              Batch Conversion Queue
            </h3>
            <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase ${statusPillClass(batch.status)}`}>
              {batch.status}
            </span>
            <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              #{batch.batch_id.slice(0, 12)}
            </span>
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Stateless temporary workspace · Refresh-safe reconnect until {expiresLabel} ·{" "}
            <strong>{batch.completed_files}</strong>/{batch.total_files} completed
            {batch.failed_files > 0 ? ` · ${batch.failed_files} failed` : ""}
            {batch.cancelled_files > 0 ? ` · ${batch.cancelled_files} cancelled` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleCopyLink}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:border-[#0463c2] dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            {copiedLink ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
            {copiedLink ? "Link Copied" : "Reconnect Link"}
          </button>

          {!isTerminal && (batch.queued_files > 0 || batch.processing_files > 0) && (
            <button
              type="button"
              disabled={busy}
              onClick={() => onCancel()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300"
            >
              <XCircle className="h-3.5 w-3.5" />
              Cancel Pending
            </button>
          )}

          {batch.failed_files > 0 && (
            <button
              type="button"
              disabled={busy}
              onClick={() => onRetry()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#ff9800] bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50 dark:bg-amber-950/40 dark:text-amber-200"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Retry Failed ({batch.failed_files})
            </button>
          )}

          {batch.zip_download_url && batch.completed_files > 0 && (
            <a
              href={batch.zip_download_url}
              download={`fms-batch-${batch.batch_id.slice(0, 8)}.zip`}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#0463c2] px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-[#0d4073]"
            >
              <FileArchive className="h-3.5 w-3.5" />
              Download All ZIP ({batch.completed_files})
            </a>
          )}

          {isTerminal && (
            <button
              type="button"
              onClick={onNewBatch}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-[#0463c2] dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              New Batch
            </button>
          )}
        </div>
      </div>

      {/* Live AI working & queue banner while batch has active or queued requests */}
      {!isTerminal && (batch.processing_files > 0 || batch.queued_files > 0) && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#d6e5f5] bg-gradient-to-r from-[#f0f6fd] via-white to-[#f0f6fd] px-4 py-3 dark:border-[#0d4073] dark:from-[#0d4073]/50 dark:via-slate-900 dark:to-[#0d4073]/50">
          <div className="flex items-center gap-3">
            <div className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-tr from-[#0463c2] to-[#3a5999] text-white shadow-sm">
              <Sparkles className="h-4 w-4 animate-pulse" />
              <span className="absolute -inset-0.5 rounded-xl border border-[#0463c2]/40 animate-ping" />
            </div>
            <div>
              <div className="flex items-center gap-2 text-xs font-bold text-[#0d4073] dark:text-sky-200">
                <span>AI Engine Working</span>
                <span className="inline-flex items-center gap-0.5">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#0463c2] animate-bounce dark:bg-sky-300" style={{ animationDelay: "0ms" }} />
                  <span className="h-1.5 w-1.5 rounded-full bg-[#0463c2] animate-bounce dark:bg-sky-300" style={{ animationDelay: "150ms" }} />
                  <span className="h-1.5 w-1.5 rounded-full bg-[#0463c2] animate-bounce dark:bg-sky-300" style={{ animationDelay: "300ms" }} />
                </span>
              </div>
              <p className="text-[11px] text-slate-600 dark:text-slate-300">
                <strong>{batch.processing_files}</strong> actively processing
                {batch.queued_files > 0 ? ` · ${batch.queued_files} waiting in queue (auto-starts as workers free up)` : ""}
              </p>
            </div>
          </div>
          <span className="rounded-full bg-[#d6e5f5] px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-[#0463c2] animate-pulse dark:bg-[#0d4073] dark:text-sky-200">
            Live Queue
          </span>
        </div>
      )}

      {/* Aggregate progress */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs font-semibold text-slate-600 dark:text-slate-300">
          <span>Overall Batch Progress</span>
          <span>
            {batch.progress}% · Input {fmtBytes(batch.total_bytes)}
            {batch.output_bytes > 0 ? ` → Output ${fmtBytes(batch.output_bytes)}` : ""}
          </span>
        </div>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
          <div
            className={`h-full rounded-full transition-all duration-300 ${
              batch.failed_files > 0 && batch.completed_files === 0
                ? "bg-red-500"
                : batch.failed_files > 0
                ? "bg-[#ff9800]"
                : "bg-[#0463c2]"
            }`}
            style={{ width: `${Math.max(4, batch.progress)}%` }}
          />
        </div>
      </div>

      {/* Individual tasks */}
      <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900">
        {batch.items.map((item) => {
          const outBytes = (item.result_sizes || []).reduce((a, b) => a + b, 0);
          return (
            <div key={item.task_id} className="flex flex-col gap-2.5 p-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  {item.status === "completed" ? (
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                  ) : item.status === "failed" ? (
                    <AlertCircle className="h-4 w-4 shrink-0 text-red-600" />
                  ) : item.status === "processing" ? (
                    <Loader2 className="h-4 w-4 shrink-0 animate-spin text-[#0463c2]" />
                  ) : (
                    <XCircle className="h-4 w-4 shrink-0 text-slate-400" />
                  )}
                  <span className="truncate text-xs font-semibold text-slate-800 dark:text-slate-100">
                    {item.filename}
                  </span>
                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${statusPillClass(item.status)}`}>
                    {item.status}
                  </span>
                  <span className="text-[11px] text-slate-400">
                    {fmtBytes(item.size_bytes)}
                    {outBytes > 0 ? ` → ${fmtBytes(outBytes)}` : ""}
                    {item.duration_ms > 0 ? ` · ${(item.duration_ms / 1000).toFixed(2)}s` : ""}
                    {item.attempts > 1 ? ` · Attempt #${item.attempts}` : ""}
                  </span>
                </div>

                {(item.status === "queued" || item.status === "processing") && (
                  <div className="h-1.5 w-full max-w-md overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                    <div
                      className="h-full rounded-full bg-[#0463c2] transition-all"
                      style={{ width: `${Math.max(8, item.progress)}%` }}
                    />
                  </div>
                )}

                {item.error && (
                  <p className="rounded-md bg-red-50 px-2.5 py-1 text-[11px] font-medium text-red-700 dark:bg-red-950/50 dark:text-red-300">
                    {item.error}
                  </p>
                )}
              </div>

              <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                {isPreviewable(item) && (
                  <button
                    type="button"
                    disabled={previewLoadingTaskId === item.task_id}
                    onClick={() => onPreviewItem(item)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:border-[#0463c2] disabled:cursor-wait disabled:opacity-75 dark:border-slate-700 dark:text-slate-200"
                  >
                    {previewLoadingTaskId === item.task_id ? (
                      <>
                        <Loader2 className="h-3 w-3 animate-spin text-[#0463c2]" />
                        Loading…
                      </>
                    ) : (
                      <>
                        <Eye className="h-3 w-3" />
                        Preview
                      </>
                    )}
                  </button>
                )}

                {item.status === "completed" && item.download_url && (
                  <a
                    href={item.download_url}
                    download={item.result_names?.[0] || undefined}
                    className="inline-flex items-center gap-1 rounded-lg bg-[#0463c2] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#0d4073]"
                  >
                    <Download className="h-3 w-3" />
                    Download
                  </a>
                )}

                {(item.status === "failed" || item.status === "cancelled") && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onRetry(item.task_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-50 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300"
                  >
                    <RotateCcw className="h-3 w-3" />
                    Retry
                  </button>
                )}

                {item.status === "queued" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onCancel(item.task_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-semibold text-slate-600 hover:border-red-300 hover:text-red-600 dark:border-slate-700 dark:text-slate-300"
                  >
                    Cancel
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Preview outlet for selected item */}
      {children}
    </div>
  );
};
