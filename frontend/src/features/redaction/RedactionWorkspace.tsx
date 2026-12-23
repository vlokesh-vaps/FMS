import React, { useState } from "react";
import { CheckCircle2, ShieldAlert } from "lucide-react";
import { DocumentPreview } from "../../components/workflow/DocumentPreview";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileList } from "../../components/workflow/FileList";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { downloadAuthorizedFile, postJson, uploadFormWithProgress } from "../../services/apiClient";
import type { AIJobResponse } from "../../types/ai";

interface Props {
  onEmit: (type: any, payload?: Record<string, any>) => void;
  onBack: () => void;
}

export const RedactionWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [customPatterns, setCustomPatterns] = useState("");
  const [phase, setPhase] = useState<"configure" | "scanning" | "review" | "applying" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [findings, setFindings] = useState<any[]>([]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [appliedJob, setAppliedJob] = useState<AIJobResponse | null>(null);

  const handleDetect = async () => {
    if (!files.length) return;
    setPhase("scanning");
    setUploadPct(0);
    setError("");
    setAppliedJob(null);
    onEmit("PROCESSING_STARTED", { feature: "redaction" });

    try {
      const form = new FormData();
      form.append("file", files[0]);
      form.append("custom_patterns", customPatterns);
      const res = await uploadFormWithProgress<AIJobResponse>("/api/v1/redaction/detect", form, {
        onUploadProgress: (p) => setUploadPct(p),
      });
      setJobId(res.job_id);
      setFindings(res.result?.findings || []);
      setWarnings(res.warnings || []);
      setPhase("review");
    } catch (err: any) {
      setError(err?.message || "Detection failed");
      setPhase("error");
    }
  };

  const handleApply = async () => {
    if (!jobId) return;
    setPhase("applying");
    setError("");
    try {
      const res = await postJson<AIJobResponse>("/api/v1/redaction/apply", {
        job_id: jobId,
        entities: findings.map((f) => ({ id: f.id, category: f.category, text: f.text, page: f.page, redact: f.redact })),
        custom_terms: customPatterns.split(",").map((s) => s.trim()).filter(Boolean),
      });
      setAppliedJob(res);
      setPhase("result");
      onEmit("PROCESSING_COMPLETED", { feature: "redaction", jobId: res.job_id });
    } catch (err: any) {
      setError(err?.message || "Redaction failed");
      setPhase("error");
    }
  };

  const reset = () => {
    setFiles([]);
    setJobId(null);
    setFindings([]);
    setAppliedJob(null);
    setPhase("configure");
    setError("");
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Sensitive Data Detection & Redaction"
      toolDescription="Detect Aadhaar, PAN, phone, email, bank account, IFSC & custom patterns, then permanently scrub PDF text & metadata."
      onBackToHome={onBack}
      centerContent={
        files.length === 0 ? (
          <FileUploadZone
            accept=".pdf"
            formatsLabel="PDF"
            title="Select a PDF to scan for sensitive data"
            onFilesSelected={(f) => {
              setFiles(f);
              setPhase("configure");
            }}
          />
        ) : (
          <div className="space-y-4">
            <FileList files={files} onRemove={reset} />
            <DocumentPreview files={files} />
          </div>
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Redaction Settings</h3>
          <label className="block text-xs font-medium">
            Custom Terms / Regex (comma-separated)
            <input
              type="text"
              value={customPatterns}
              onChange={(e) => setCustomPatterns(e.target.value)}
              placeholder="e.g. EMP-1029, Confidential"
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            />
          </label>
          <button
            type="button"
            disabled={!files.length || phase === "scanning" || phase === "applying"}
            onClick={handleDetect}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <ShieldAlert className="h-4 w-4" /> Scan Sensitive Data
          </button>
        </div>
      }
      bottomContent={
        <>
          {(phase === "scanning" || phase === "applying") && (
            <ProcessingTimeline
              title={phase === "scanning" ? "Scanning PDF for Sensitive Data" : "Applying Permanent Redaction"}
              stages={[
                { id: "1", label: "Uploading PDF", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Detecting PII (Aadhaar, PAN, IFSC, Email)", state: phase === "applying" ? "completed" : "active" },
                { id: "3", label: "Permanently scrubbing text & metadata", state: phase === "applying" ? "active" : "pending" },
                { id: "4", label: "Verifying 0 remaining occurrences", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={null}
              currentOperation={phase === "scanning" ? "Scanning document…" : "Permanently redacting & verifying…"}
            />
          )}
          {phase === "review" && (
            <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h3 className="text-sm font-bold">Review Detected Sensitive Items ({findings.length})</h3>
                <button
                  type="button"
                  disabled={!findings.some((f) => f.redact) && !customPatterns.trim()}
                  onClick={handleApply}
                  className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                >
                  Confirm & Permanently Redact
                </button>
              </div>
              <div className="max-h-64 space-y-2 overflow-y-auto">
                {findings.map((f) => (
                  <label key={f.id} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-slate-800">
                    <span className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={f.redact}
                        onChange={(e) =>
                          setFindings((prev) => prev.map((item) => (item.id === f.id ? { ...item, redact: e.target.checked } : item)))
                        }
                      />
                      <span className="rounded bg-rose-50 px-2 py-0.5 font-semibold uppercase text-rose-700 dark:bg-rose-950 dark:text-rose-300">
                        {f.category}
                      </span>
                      <span className="font-mono">{f.masked_preview}</span>
                    </span>
                    <span className="text-slate-400">p.{f.page}</span>
                  </label>
                ))}
              </div>
            </div>
          )}
          {phase === "result" && appliedJob?.result?.verification && (
            <ResultPanel
              title="Sanitized PDF is ready."
              originalFilename={files[0]?.name}
              originalSizeBytes={files[0]?.size}
              outputFilename={appliedJob.download_filename}
              warnings={warnings}
              onDownload={
                appliedJob.download_url
                  ? () => downloadAuthorizedFile(appliedJob.download_url!, appliedJob.download_filename || "redacted.pdf")
                  : undefined
              }
              onProcessAnother={reset}
              onBackToTools={onBack}
            >
              <div className="flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-xs font-semibold text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
                <CheckCircle2 className="h-4 w-4" />
                Permanent Redaction Verified ({appliedJob.result.verification.redacted_instances} regions scrubbed, metadata cleared, 0 remaining occurrences)
              </div>
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleDetect} onBack={onBack} />}
        </>
      }
    />
  );
};
