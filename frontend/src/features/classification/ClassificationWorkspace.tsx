import React, { useState } from "react";
import { FolderTree, Tags } from "lucide-react";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileList } from "../../components/workflow/FileList";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { uploadFormWithProgress } from "../../services/apiClient";
import type { AIJobResponse } from "../../types/ai";

interface Props {
  onEmit: (type: any, payload?: Record<string, any>) => void;
  onBack: () => void;
}

export const ClassificationWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [items, setItems] = useState<any[]>([]);

  const handleClassify = async () => {
    if (!files.length) return;
    setPhase("processing");
    setUploadPct(0);
    setError("");
    onEmit("PROCESSING_STARTED", { feature: "classification", count: files.length });

    try {
      const form = new FormData();
      const isBulk = files.length > 1;
      if (isBulk) files.forEach((f) => form.append("files", f));
      else form.append("file", files[0]);
      const res = await uploadFormWithProgress<AIJobResponse>(
        isBulk ? "/api/v1/classification/bulk" : "/api/v1/classification/classify",
        form,
        { onUploadProgress: (p) => setUploadPct(p) }
      );
      const list = res.result?.classifications || (res.result ? [res.result] : []);
      setItems(list);
      setWarnings(res.warnings || []);
      setPhase("result");
      onEmit("PROCESSING_COMPLETED", { feature: "classification", jobId: res.job_id });
    } catch (err: any) {
      setError(err?.message || "Classification failed");
      setPhase("error");
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Smart Document Classification"
      toolDescription="Detect document type, department, category, tags, and recommended FMS folder (never auto-moves FMS files)."
      onBackToHome={onBack}
      centerContent={
        files.length === 0 ? (
          <FileUploadZone
            multiple
            accept=".pdf,.docx,.png,.jpg,.jpeg,.tiff"
            formatsLabel="PDF, DOCX, Images"
            title="Select document(s) to classify"
            onFilesSelected={(f) => {
              setFiles(f);
              setPhase("configure");
            }}
          />
        ) : (
          <FileList
            files={files}
            allowAddMore
            onAddMore={(m) => setFiles((p) => [...p, ...m])}
            onRemove={(idx) => setFiles((p) => p.filter((_, i) => i !== idx))}
          />
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Classification Mode</h3>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Supports single or bulk upload (up to 20 files). Recommendations are read-only and never automatically move files in VAPS FMS.
          </p>
          <button
            type="button"
            disabled={!files.length || phase === "processing"}
            onClick={handleClassify}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Tags className="h-4 w-4" /> Classify Document(s)
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading document(s)", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Extracting content & signals", state: uploadPct === 100 ? "active" : "pending" },
                { id: "3", label: "AI taxonomy & folder recommendation", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={null}
              currentOperation="Classifying document(s)…"
            />
          )}
          {phase === "result" && items.length > 0 && (
            <ResultPanel
              title={`Classified ${items.length} document(s)`}
              warnings={warnings}
              onProcessAnother={() => {
                setFiles([]);
                setItems([]);
                setPhase("configure");
              }}
              onBackToTools={onBack}
            >
              <div className="space-y-3">
                {items.map((item, idx) => (
                  <div key={idx} className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h4 className="text-sm font-bold">{item.filename}</h4>
                      <span className="rounded-full bg-sky-50 px-3 py-1 text-xs font-semibold text-sky-700 dark:bg-sky-950 dark:text-sky-300">
                        Confidence: {Math.round((item.confidence || 0) * 100)}%
                      </span>
                    </div>
                    <div className="mt-2 grid gap-2 text-xs sm:grid-cols-4">
                      <div><span className="text-slate-400">Type:</span> <strong>{item.document_type}</strong></div>
                      <div><span className="text-slate-400">Department:</span> <strong>{item.department}</strong></div>
                      <div><span className="text-slate-400">Category:</span> <strong>{item.category} / {item.subcategory}</strong></div>
                      <div className="flex items-center gap-1"><FolderTree className="h-3.5 w-3.5 text-slate-400" /> <strong>{item.recommended_folder}</strong></div>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      {(item.tags || []).map((t: string, ti: number) => (
                        <span key={ti} className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] dark:bg-slate-800">#{t}</span>
                      ))}
                      {item.requires_manual_review && (
                        <span className="ml-auto rounded-md bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                          Manual Review Recommended
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleClassify} onBack={onBack} />}
        </>
      }
    />
  );
};
