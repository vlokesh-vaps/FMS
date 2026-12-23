import React, { useState } from "react";
import { GitCompare } from "lucide-react";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileList } from "../../components/workflow/FileList";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { downloadAuthorizedFile, uploadFormWithProgress } from "../../services/apiClient";
import type { AIJobResponse } from "../../types/ai";

interface Props {
  onEmit: (type: any, payload?: Record<string, any>) => void;
  onBack: () => void;
}

export const ComparisonWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [fileA, setFileA] = useState<File[]>([]);
  const [fileB, setFileB] = useState<File[]>([]);
  const [exportFormat, setExportFormat] = useState("pdf");
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [job, setJob] = useState<AIJobResponse | null>(null);

  const handleCompare = async () => {
    if (!fileA.length || !fileB.length) return;
    setPhase("processing");
    setUploadPct(0);
    setError("");
    onEmit("PROCESSING_STARTED", { feature: "comparison" });

    try {
      const form = new FormData();
      form.append("file_a", fileA[0]);
      form.append("file_b", fileB[0]);
      form.append("export_format", exportFormat);
      const res = await uploadFormWithProgress<AIJobResponse>("/api/v1/comparison/compare", form, {
        onUploadProgress: (p) => setUploadPct(p),
      });
      setJob(res);
      setPhase("result");
      onEmit("PROCESSING_COMPLETED", { feature: "comparison", jobId: res.job_id });
    } catch (err: any) {
      setError(err?.message || "Comparison failed");
      setPhase("error");
    }
  };

  const reset = () => {
    setFileA([]);
    setFileB([]);
    setJob(null);
    setPhase("configure");
    setError("");
  };

  const data = job?.result;

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Document Comparison"
      toolDescription="Compare PDF vs PDF, DOCX vs DOCX, or PDF vs DOCX with deterministic & semantic diffs."
      onBackToHome={onBack}
      centerContent={
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-3">
            <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Document A (Original)</p>
            {fileA.length === 0 ? (
              <FileUploadZone accept=".pdf,.docx" formatsLabel="PDF, DOCX" title="Select Document A" onFilesSelected={setFileA} />
            ) : (
              <FileList files={fileA} onRemove={() => setFileA([])} />
            )}
          </div>
          <div className="space-y-3">
            <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Document B (Revised)</p>
            {fileB.length === 0 ? (
              <FileUploadZone accept=".pdf,.docx" formatsLabel="PDF, DOCX" title="Select Document B" onFilesSelected={setFileB} />
            ) : (
              <FileList files={fileB} onRemove={() => setFileB([])} />
            )}
          </div>
        </div>
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Comparison Settings</h3>
          <label className="block text-xs font-medium">
            Report Export Format
            <select
              value={exportFormat}
              onChange={(e) => setExportFormat(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="pdf">PDF Report</option>
              <option value="docx">DOCX Report</option>
            </select>
          </label>
          <button
            type="button"
            disabled={!fileA.length || !fileB.length || phase === "processing"}
            onClick={handleCompare}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <GitCompare className="h-4 w-4" /> Compare Documents
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading Document A & B", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Parsing paragraphs & tables", state: uploadPct === 100 ? "active" : "pending" },
                { id: "3", label: "Deterministic diff & semantic summary", state: "pending" },
                { id: "4", label: "Building comparison report", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={null}
              currentOperation="Comparing documents…"
            />
          )}
          {phase === "result" && data && (
            <ResultPanel
              originalFilename={`${fileA[0]?.name} vs ${fileB[0]?.name}`}
              outputFilename={job?.download_filename}
              warnings={job?.warnings}
              onDownload={
                job?.download_url
                  ? () => downloadAuthorizedFile(job.download_url!, job.download_filename || `comparison.${exportFormat}`)
                  : undefined
              }
              onProcessAnother={reset}
              onBackToTools={onBack}
            >
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="rounded-xl bg-emerald-50 px-3 py-1.5 text-sm font-bold text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                    {data.similarity_percentage}% Similarity
                  </span>
                  <span className="text-xs text-slate-500">
                    +{data.stats?.added} added · -{data.stats?.deleted} deleted · ~{data.stats?.modified} modified
                  </span>
                </div>
                <p className="rounded-xl bg-slate-50 p-3.5 text-sm dark:bg-slate-800/60">{data.semantic_summary}</p>
                <div className="max-h-72 space-y-2 overflow-y-auto">
                  {(data.changes || []).map((c: any, idx: number) => (
                    <div key={idx} className="rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800">
                      <span className="font-bold uppercase text-slate-500">{c.type}</span>
                      {c.before && <p className="mt-1 rounded bg-rose-50 p-1.5 text-rose-800 dark:bg-rose-950/40 dark:text-rose-300">- {c.before}</p>}
                      {c.after && <p className="mt-1 rounded bg-emerald-50 p-1.5 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300">+ {c.after}</p>}
                    </div>
                  ))}
                </div>
              </div>
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleCompare} onBack={onBack} />}
        </>
      }
    />
  );
};
