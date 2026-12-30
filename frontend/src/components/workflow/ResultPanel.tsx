import React from "react";
import { ArrowLeft, ArrowRight, CheckCircle2, Download, Eye, Loader2, RotateCcw } from "lucide-react";
import { formatBytes } from "./FileList";
import { WarningBanner } from "../WarningBanner";

export interface ChainOption {
  toolId: string;
  label: string;
}

interface ResultPanelProps {
  title?: string;
  originalFilename?: string;
  originalSizeBytes?: number;
  outputFilename?: string;
  processedSizeBytes?: number;
  warnings?: string[];
  onDownload?: () => void;
  downloadHref?: string;
  itemUrls?: Array<{ url: string; name: string }>;
  onPreview?: () => void;
  previewLoading?: boolean;
  onProcessAnother: () => void;
  onBackToTools: () => void;
  chainOptions?: ChainOption[];
  onChainToTool?: (toolId: string) => void;
  children?: React.ReactNode;
}

export const ResultPanel: React.FC<ResultPanelProps> = ({
  title = "Your document is ready.",
  originalFilename,
  originalSizeBytes,
  outputFilename,
  processedSizeBytes,
  warnings,
  onDownload,
  downloadHref,
  itemUrls,
  onPreview,
  previewLoading = false,
  onProcessAnother,
  onBackToTools,
  chainOptions,
  onChainToTool,
  children,
}) => {
  const reductionPct =
    originalSizeBytes && processedSizeBytes && originalSizeBytes > 0
      ? Math.round(((originalSizeBytes - processedSizeBytes) / originalSizeBytes) * 100)
      : null;

  return (
    <div className="space-y-4 rounded-2xl border border-emerald-200 bg-white p-6 shadow-sm dark:border-emerald-900/60 dark:bg-slate-900">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600 dark:bg-emerald-950/70 dark:text-emerald-400">
            <CheckCircle2 className="h-6 w-6" />
          </div>
          <div>
            <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">{title}</h3>
            <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
              {originalFilename && (
                <span>
                  Input: <strong className="text-slate-700 dark:text-slate-300">{originalFilename}</strong>
                  {originalSizeBytes !== undefined ? ` (${formatBytes(originalSizeBytes)})` : ""}
                </span>
              )}
              {outputFilename && (
                <span>
                  Output: <strong className="text-slate-700 dark:text-slate-300">{outputFilename}</strong>
                  {processedSizeBytes !== undefined ? ` (${formatBytes(processedSizeBytes)})` : ""}
                </span>
              )}
              {reductionPct !== null && processedSizeBytes !== undefined && (
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 font-semibold text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                  {reductionPct > 0 ? `${reductionPct}% smaller` : "Optimized"}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {onDownload && (
            <button
              type="button"
              onClick={onDownload}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700"
            >
              <Download className="h-4 w-4" /> Download {outputFilename ? `(${outputFilename.split(".").pop()?.toUpperCase()})` : "Output"}
            </button>
          )}
          {downloadHref && !onDownload && (
            <a
              href={downloadHref}
              download={itemUrls && itemUrls.length > 1 ? "results.zip" : outputFilename || undefined}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700"
            >
              <Download className="h-4 w-4" /> Download {itemUrls && itemUrls.length > 1 ? "All (ZIP)" : "Result"}
            </a>
          )}
          {onPreview && (
            <button
              type="button"
              disabled={previewLoading}
              onClick={onPreview}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold transition hover:bg-slate-100 disabled:cursor-wait disabled:opacity-75 dark:border-slate-700 dark:hover:bg-slate-800"
            >
              {previewLoading ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[#0463c2]" /> Loading Preview…
                </>
              ) : (
                <>
                  <Eye className="h-3.5 w-3.5" /> Preview
                </>
              )}
            </button>
          )}
        </div>
      </div>

      {itemUrls && itemUrls.length > 1 && (
        <div className="flex flex-wrap gap-2 rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
          <span className="w-full text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Individual Files ({itemUrls.length})
          </span>
          {itemUrls.map((it, idx) => (
            <a
              key={idx}
              href={it.url}
              download={it.name}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium hover:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
            >
              <Download className="h-3 w-3 text-blue-600" /> {it.name}
            </a>
          ))}
        </div>
      )}

      <WarningBanner warnings={warnings} />

      {children}

      {chainOptions && chainOptions.length > 0 && onChainToTool && (
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
          <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
            Continue with output:
          </span>
          {chainOptions.map((opt) => (
            <button
              key={opt.toolId}
              type="button"
              onClick={() => onChainToTool(opt.toolId)}
              className="inline-flex items-center gap-1 rounded-lg bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-100 dark:bg-blue-950/60 dark:text-blue-300"
            >
              {opt.label} <ArrowRight className="h-3 w-3" />
            </button>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4 dark:border-slate-800">
        <button
          type="button"
          onClick={onProcessAnother}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          <RotateCcw className="h-3.5 w-3.5" /> Process Another File
        </button>
        <button
          type="button"
          onClick={onBackToTools}
          className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Tools
        </button>
      </div>
    </div>
  );
};
