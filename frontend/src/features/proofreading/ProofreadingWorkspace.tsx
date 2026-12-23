import React, { useState } from "react";
import { Check, Download, SpellCheck, X } from "lucide-react";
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

export const ProofreadingWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [tone, setTone] = useState("professional");
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [originalText, setOriginalText] = useState("");
  const [suggestions, setSuggestions] = useState<Array<{ id: string; original: string; corrected: string; category: string; reason: string; accepted: boolean }>>([]);
  const [exporting, setExporting] = useState(false);

  const handleAnalyze = async () => {
    if (!files.length) return;
    setPhase("processing");
    setUploadPct(0);
    setError("");
    onEmit("PROCESSING_STARTED", { feature: "proofreading" });
    try {
      const form = new FormData();
      form.append("file", files[0]);
      form.append("tone", tone);
      const res = await uploadFormWithProgress<AIJobResponse>("/api/v1/proofreading/correct", form, {
        onUploadProgress: (p) => setUploadPct(p),
      });
      const data = res.result || {};
      setOriginalText(data.original_text || "");
      setSuggestions((data.suggestions || []).map((s: any) => ({ ...s, accepted: true })));
      setWarnings(res.warnings || []);
      setPhase("result");
      onEmit("PROCESSING_COMPLETED", { feature: "proofreading", jobId: res.job_id });
    } catch (err: any) {
      setError(err?.message || "Proofreading failed");
      setPhase("error");
    }
  };

  const handleExport = async (format: "docx" | "pdf") => {
    setExporting(true);
    try {
      const res: any = await postJson("/api/v1/proofreading/export", {
        original_text: originalText,
        suggestions: suggestions.map((s) => ({ original: s.original, corrected: s.corrected, accepted: s.accepted })),
        output_format: format,
        title: files[0]?.name || "Proofread Document",
      });
      if (res.download_url) {
        await downloadAuthorizedFile(res.download_url, res.download_filename || `proofread.${format}`);
      }
    } catch (err: any) {
      setError(err?.message || "Export failed");
    } finally {
      setExporting(false);
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Document Proofreading"
      toolDescription="Fix grammar, spelling, punctuation, and business tone with accept/reject suggestions & DOCX/PDF export."
      onBackToHome={onBack}
      centerContent={
        files.length === 0 ? (
          <FileUploadZone
            accept=".pdf,.docx"
            formatsLabel="PDF, DOCX"
            title="Select a document to proofread"
            onFilesSelected={(f) => {
              setFiles(f);
              setPhase("configure");
            }}
          />
        ) : (
          <FileList files={files} onRemove={() => setFiles([])} />
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Proofreading Settings</h3>
          <label className="block text-xs font-medium">
            Target Writing Tone
            <select
              value={tone}
              onChange={(e) => setTone(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="professional">Professional English</option>
              <option value="business">Business English</option>
              <option value="formal">Formal Writing</option>
            </select>
          </label>
          <button
            type="button"
            disabled={!files.length || phase === "processing"}
            onClick={handleAnalyze}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <SpellCheck className="h-4 w-4" /> Proofread Document
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading document", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Extracting paragraphs", state: uploadPct === 100 ? "active" : "pending" },
                { id: "3", label: "AI grammar & tone review", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={null}
              currentOperation="Analyzing grammar and style…"
            />
          )}
          {phase === "result" && (
            <ResultPanel
              title={`Found ${suggestions.length} suggestion(s)`}
              originalFilename={files[0]?.name}
              warnings={warnings}
              onProcessAnother={() => {
                setFiles([]);
                setOriginalText("");
                setSuggestions([]);
                setPhase("configure");
              }}
              onBackToTools={onBack}
            >
              <div className="space-y-3">
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={exporting}
                    onClick={() => handleExport("docx")}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-blue-700"
                  >
                    <Download className="h-3.5 w-3.5" /> Export Corrected DOCX
                  </button>
                  <button
                    type="button"
                    disabled={exporting}
                    onClick={() => handleExport("pdf")}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3.5 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700"
                  >
                    <Download className="h-3.5 w-3.5" /> Export Corrected PDF
                  </button>
                </div>
                {suggestions.length === 0 ? (
                  <p className="text-xs text-slate-500">No grammar or spelling issues found. You can export the clean document above.</p>
                ) : (
                  <div className="max-h-72 space-y-2 overflow-y-auto">
                    {suggestions.map((s) => (
                      <div key={s.id} className="rounded-xl border border-slate-200 p-3 text-xs dark:border-slate-800">
                        <div className="flex items-center justify-between gap-2">
                          <span className="rounded bg-slate-100 px-2 py-0.5 font-medium uppercase text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                            {s.category}
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              setSuggestions((prev) =>
                                prev.map((item) => (item.id === s.id ? { ...item, accepted: !item.accepted } : item))
                              )
                            }
                            className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-semibold ${
                              s.accepted
                                ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                                : "bg-slate-100 text-slate-500 dark:bg-slate-800"
                            }`}
                          >
                            {s.accepted ? <Check className="h-3.5 w-3.5" /> : <X className="h-3.5 w-3.5" />}
                            {s.accepted ? "Accepted" : "Rejected"}
                          </button>
                        </div>
                        <p className="mt-2 text-rose-600 line-through dark:text-rose-400">{s.original}</p>
                        <p className="mt-1 font-medium text-emerald-700 dark:text-emerald-300">{s.corrected}</p>
                        {s.reason && <p className="mt-1 text-slate-400">{s.reason}</p>}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleAnalyze} onBack={onBack} />}
        </>
      }
    />
  );
};
