import React from "react";
import { AlertCircle, ArrowLeft, RotateCcw } from "lucide-react";

interface ErrorPanelProps {
  message: string;
  onRetry?: () => void;
  onBack?: () => void;
}

export const ErrorPanel: React.FC<ErrorPanelProps> = ({ message, onRetry, onBack }) => {
  return (
    <div className="rounded-2xl border border-rose-200 bg-rose-50/70 p-5 dark:border-rose-900/60 dark:bg-rose-950/30">
      <div className="flex items-start gap-3">
        <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600 dark:text-rose-400" />
        <div className="flex-1">
          <h3 className="text-sm font-bold text-rose-900 dark:text-rose-200">Processing could not be completed</h3>
          <p className="mt-1 text-xs text-rose-700 dark:text-rose-300">{message}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
              >
                <RotateCcw className="h-3.5 w-3.5" /> Try Again
              </button>
            )}
            {onBack && (
              <button
                type="button"
                onClick={onBack}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-800 dark:bg-slate-900 dark:text-rose-300"
              >
                <ArrowLeft className="h-3.5 w-3.5" /> Back to Tools
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
