import React, { useState } from "react";
import { Sparkles } from "lucide-react";
import { DocumentPreview } from "../../components/workflow/DocumentPreview";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileList } from "../../components/workflow/FileList";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { downloadAuthorizedFile, pollJob, uploadFormWithProgress } from "../../services/apiClient";
import type { AIJobResponse } from "../../types/ai";

interface Props {
  onEmit: (type: any, payload?: Record<string, any>) => void;
  onBack: () => void;
}

export const SummaryWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [detailLevel, setDetailLevel] = useState("standard");
  const [exportFormat, setExportFormat] = useState("pdf");
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [backendPct, setBackendPct] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [job, setJob] = useState<AIJobResponse | null>(null);

  const handleRun = async () => {
    if (!files.length) return;
    setPhase("processing");
    setUploadPct(0);
    setBackendPct(null);
    setError("");
    onEmit("PROCESSING_STARTED", { feature: "summary", filename: files[0].name });

    try {
      const form = new FormData();
      form.append("file", files[0]);
      form.append("detail_level", detailLevel);
      form.append("export_format", exportFormat);

      let res = await uploadFormWithProgress<AIJobResponse>("/api/v1/summary/summarize", form, {
        onUploadProgress: (p) => setUploadPct(p),
      });
      setUploadPct(100);
      if (!res.sync && res.status !== "completed") {
        res = await pollJob(res.job_id, (p) => setBackendPct(p));
      }
      setJob(res);
      setPhase("result");
      onEmit("PROCESSING_COMPLETED", { feature: "summary", jobId: res.job_id, status: "completed" });
    } catch (err: any) {
      const msg = err?.message || "Failed to summarize document";
      setError(msg);
      setPhase("error");
      onEmit("APPLICATION_ERROR", { feature: "summary", error: msg });
    }
  };

  const reset = () => {
    setFiles([]);
    setJob(null);
    setPhase("configure");
    setError("");
  };

  const summary = job?.result;

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Document Summary"
      toolDescription="Generate an executive summary, key takeaways, and action items (≤ 5 MB instant sync)."
      onBackToHome={onBack}
      centerContent={
        files.length === 0 ? (
          <FileUploadZone
            accept=".pdf,.docx,.png,.jpg,.jpeg,.tiff"
            formatsLabel="PDF, DOCX, Images"
            maxSizeLabel="≤ 5 MB Instant · Max 25 MB"
            title="Select a document to summarize"
            onFilesSelected={(f) => {
              setFiles(f);
              setPhase("configure");
            }}
          />
        ) : (
          <div className="space-y-4">
            <FileList files={files} onRemove={() => setFiles([])} />
            <DocumentPreview files={files} />
          </div>
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Summary Settings</h3>
          <label className="block text-xs font-medium">
            Summary Detail
            <select
              value={detailLevel}
              onChange={(e) => setDetailLevel(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="brief">Brief</option>
              <option value="standard">Standard</option>
              <option value="detailed">Detailed</option>
            </select>
          </label>
          <label className="block text-xs font-medium">
            Export Format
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
            disabled={!files.length || phase === "processing"}
            onClick={handleRun}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Sparkles className="h-4 w-4" /> Generate Summary
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Upload validation", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Document parsing & OCR", state: uploadPct === 100 ? "active" : "pending" },
                { id: "3", label: "AI summarization (LangGraph)", state: backendPct && backendPct >= 50 ? "active" : "pending" },
                { id: "4", label: "Generating export report", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={backendPct}
              currentOperation="Analyzing document content…"
            />
          )}
          {phase === "result" && summary && (
            <ResultPanel
              originalFilename={files[0]?.name}
              originalSizeBytes={files[0]?.size}
              outputFilename={job?.download_filename}
              warnings={job?.warnings}
              onDownload={
                job?.download_url
                  ? () => downloadAuthorizedFile(job.download_url!, job.download_filename || `summary.${exportFormat}`)
                  : undefined
              }
              onProcessAnother={reset}
              onBackToTools={onBack}
            >
              <div className="space-y-3">
                <div className="rounded-xl bg-slate-50 p-4 text-sm leading-relaxed dark:bg-slate-800/60">
                  {summary.executive_summary}
                </div>
                {Array.isArray(summary.key_points) && summary.key_points.length > 0 && (
                  <ul className="list-disc space-y-1 pl-5 text-sm">
                    {summary.key_points.map((pt: string, i: number) => (
                      <li key={i}>{pt}</li>
                    ))}
                  </ul>
                )}
              </div>
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleRun} onBack={onBack} />}
        </>
      }
    />
  );
};
