import React from "react";
import { CheckCircle2, Circle, Loader2, Sparkles, XCircle } from "lucide-react";

export type StageState = "pending" | "active" | "completed" | "failed";

export interface ProcessingStage {
  id: string;
  label: string;
  state: StageState;
}

interface ProcessingTimelineProps {
  title?: string;
  stages: ProcessingStage[];
  uploadProgress: number | null;
  backendProgress: number | null; // null = indeterminate
  currentOperation: string;
  onCancel?: () => void;
}

export const ProcessingTimeline: React.FC<ProcessingTimelineProps> = ({
  title = "AI Engine Working",
  stages,
  uploadProgress,
  backendProgress,
  currentOperation,
  onCancel,
}) => {
  const isWaitingInQueue = uploadProgress === 100 && (backendProgress === null || backendProgress < 15);
  return (
    <div
      className="rounded-2xl border border-[#d6e5f5] bg-white p-6 shadow-sm dark:border-[#0d4073] dark:bg-slate-900"
      role="status"
      aria-live="polite"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3.5">
          <div className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-tr from-[#0463c2] to-[#3a5999] text-white shadow-md">
            <Sparkles className="h-5 w-5 animate-pulse" />
            <span className="absolute -inset-1 rounded-2xl border-2 border-[#0463c2]/30 animate-ping" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-base font-bold text-[#0d4073] dark:text-slate-100">{title}</h3>
              <span className="inline-flex items-center gap-1 rounded-full bg-[#d6e5f5] px-2.5 py-0.5 text-[10px] font-bold uppercase text-[#0463c2] dark:bg-[#0d4073] dark:text-sky-200">
                <span className="h-1.5 w-1.5 rounded-full bg-[#0463c2] animate-bounce dark:bg-sky-300" style={{ animationDelay: "0ms" }} />
                <span className="h-1.5 w-1.5 rounded-full bg-[#0463c2] animate-bounce dark:bg-sky-300" style={{ animationDelay: "150ms" }} />
                <span className="h-1.5 w-1.5 rounded-full bg-[#0463c2] animate-bounce dark:bg-sky-300" style={{ animationDelay: "300ms" }} />
                {isWaitingInQueue ? "In Queue / Thinking" : "Working"}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{currentOperation}</p>
          </div>
        </div>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            Cancel
          </button>
        )}
      </div>

      {isWaitingInQueue && (
        <div className="mt-3 rounded-xl border border-amber-200/80 bg-amber-50/70 px-3.5 py-2 text-[11px] font-medium text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-200">
          Your request is actively queued and starts automatically as soon as a worker slot is free — please keep this page open.
        </div>
      )}

      {/* Real upload or backend progress bar */}
      <div className="mt-4 space-y-1.5">
        <div className="flex justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
          <span>
            {uploadProgress !== null && uploadProgress < 100
              ? "Uploading document…"
              : backendProgress !== null
              ? "Processing on server…"
              : "Analyzing & preparing your file…"}
          </span>
          <span>
            {uploadProgress !== null && uploadProgress < 100
              ? `${uploadProgress}%`
              : backendProgress !== null
              ? `${backendProgress}%`
              : "Working…"}
          </span>
        </div>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-[#ecf0f5] dark:bg-slate-800">
          {uploadProgress !== null && uploadProgress < 100 ? (
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#0463c2] to-[#3a5999] transition-all duration-200"
              style={{ width: `${uploadProgress}%` }}
            />
          ) : backendProgress !== null ? (
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#0463c2] to-[#3a5999] transition-all duration-300"
              style={{ width: `${backendProgress}%` }}
            />
          ) : (
            <div className="h-full w-2/5 animate-pulse rounded-full bg-gradient-to-r from-[#0463c2] via-[#ff9800] to-[#3a5999]" />
          )}
        </div>
      </div>

      {/* Vertical processing timeline */}
      <ol className="mt-5 space-y-2.5 border-l-2 border-slate-200 pl-4 dark:border-slate-800">
        {stages.map((stage) => (
          <li key={stage.id} className="flex items-center gap-2.5 text-xs">
            {stage.state === "completed" && (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
            )}
            {stage.state === "active" && (
              <Loader2 className="h-4 w-4 shrink-0 animate-spin text-blue-600 dark:text-blue-400" />
            )}
            {stage.state === "failed" && (
              <XCircle className="h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
            )}
            {stage.state === "pending" && (
              <Circle className="h-4 w-4 shrink-0 text-slate-300 dark:text-slate-700" />
            )}
            <span
              className={
                stage.state === "completed"
                  ? "font-medium text-slate-800 dark:text-slate-200"
                  : stage.state === "active"
                  ? "font-semibold text-blue-700 dark:text-blue-300"
                  : stage.state === "failed"
                  ? "font-semibold text-rose-600"
                  : "text-slate-400 dark:text-slate-500"
              }
            >
              {stage.label}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
};
