import React from "react";
import { CheckCircle2, Circle, Loader2, XCircle } from "lucide-react";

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
  title = "Processing Your Document",
  stages,
  uploadProgress,
  backendProgress,
  currentOperation,
  onCancel,
}) => {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Loader2 className="h-5 w-5 animate-spin text-blue-600 dark:text-blue-400" />
          <div>
            <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">{title}</h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">{currentOperation}</p>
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

      {/* Real upload or backend progress bar */}
      <div className="mt-4 space-y-1.5">
        <div className="flex justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
          <span>
            {uploadProgress !== null && uploadProgress < 100
              ? "Uploading document…"
              : backendProgress !== null
              ? "Backend processing"
              : "Processing on server…"}
          </span>
          <span>
            {uploadProgress !== null && uploadProgress < 100
              ? `${uploadProgress}%`
              : backendProgress !== null
              ? `${backendProgress}%`
              : "In progress"}
          </span>
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
          {uploadProgress !== null && uploadProgress < 100 ? (
            <div
              className="h-full bg-blue-600 transition-all duration-200"
              style={{ width: `${uploadProgress}%` }}
            />
          ) : backendProgress !== null ? (
            <div
              className="h-full bg-blue-600 transition-all duration-300"
              style={{ width: `${backendProgress}%` }}
            />
          ) : (
            <div className="h-full w-1/3 animate-pulse rounded-full bg-blue-600" />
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
