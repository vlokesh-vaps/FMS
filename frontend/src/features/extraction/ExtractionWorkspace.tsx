import React, { useState } from "react";
import { FileSearch } from "lucide-react";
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

export const ExtractionWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [templateType, setTemplateType] = useState("general");
  const [customFields, setCustomFields] = useState("");
  const [exportFormat, setExportFormat] = useState("xlsx");
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [job, setJob] = useState<AIJobResponse | null>(null);

  const handleExtract = async () => {
    if (!files.length) return;
    setPhase("processing");
    setUploadPct(0);
    setError("");
    onEmit("PROCESSING_STARTED", { feature: "extraction", count: files.length });

    try {
      const form = new FormData();
      const isBulk = files.length > 1;
      if (isBulk) files.forEach((f) => form.append("files", f));
      else form.append("file", files[0]);
      form.append("template_type", templateType);
      form.append("custom_fields", customFields);
      form.append("export_format", exportFormat);
      const url = isBulk ? "/api/v1/extraction/bulk" : "/api/v1/extraction/extract";
      const res = await uploadFormWithProgress<AIJobResponse>(url, form, {
        onUploadProgress: (p) => setUploadPct(p),
      });
      setJob(res);
      setPhase("result");
      onEmit("PROCESSING_COMPLETED", { feature: "extraction", jobId: res.job_id });
    } catch (err: any) {
      setError(err?.message || "Extraction failed");
      setPhase("error");
    }
  };

  const reset = () => {
    setFiles([]);
    setJob(null);
    setPhase("configure");
    setError("");
  };

  const records = job?.result?.records || [];

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Data Extraction"
      toolDescription="Extract names, dates, amounts, invoices, or custom templates with OCR & Excel/CSV/JSON export."
      onBackToHome={onBack}
      centerContent={
        files.length === 0 ? (
          <FileUploadZone
            multiple
            accept=".pdf,.docx,.png,.jpg,.jpeg,.tiff"
            formatsLabel="PDF, DOCX, Images (OCR)"
            title="Select document(s) for data extraction"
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
          <h3 className="text-sm font-bold">Extraction Settings</h3>
          <label className="block text-xs font-medium">
            Extraction Template
            <select
              value={templateType}
              onChange={(e) => setTemplateType(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="general">General Entities</option>
              <option value="invoice">Invoice & Billing</option>
              <option value="employee">Employee / HR</option>
            </select>
          </label>
          <label className="block text-xs font-medium">
            Custom Fields (comma-separated)
            <input
              type="text"
              value={customFields}
              onChange={(e) => setCustomFields(e.target.value)}
              placeholder="e.g. Invoice No, GSTIN, Total"
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            />
          </label>
          <label className="block text-xs font-medium">
            Output Format
            <select
              value={exportFormat}
              onChange={(e) => setExportFormat(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="xlsx">Excel (.xlsx)</option>
              <option value="csv">CSV (.csv)</option>
              <option value="json">JSON (.json)</option>
            </select>
          </label>
          <button
            type="button"
            disabled={!files.length || phase === "processing"}
            onClick={handleExtract}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <FileSearch className="h-4 w-4" /> Start Extraction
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
                { id: "3", label: "AI information extraction", state: "pending" },
                { id: "4", label: `Generating ${exportFormat.toUpperCase()} output`, state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={null}
              currentOperation="Extracting structured fields…"
            />
          )}
          {phase === "result" && job?.result && (
            <ResultPanel
              title={`Extracted ${records.length} record(s)`}
              originalFilename={files.length > 1 ? `${files.length} files` : files[0]?.name}
              outputFilename={job.download_filename}
              warnings={job.warnings}
              onDownload={
                job.download_url
                  ? () => downloadAuthorizedFile(job.download_url!, job.download_filename || `extracted.${exportFormat}`)
                  : undefined
              }
              onProcessAnother={reset}
              onBackToTools={onBack}
            >
              <div className="max-h-72 overflow-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                    <tr>
                      <th className="py-2 pr-3">Field</th>
                      <th className="py-2 pr-3">Value</th>
                      <th className="py-2 pr-3">Page</th>
                      <th className="py-2">Confidence</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {records.map((r: any, i: number) => (
                      <tr key={i}>
                        <td className="py-2 pr-3 font-medium">{r.field}</td>
                        <td className="py-2 pr-3">{r.value}</td>
                        <td className="py-2 pr-3">p.{r.page}</td>
                        <td className="py-2">{Math.round((r.confidence || 0) * 100)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleExtract} onBack={onBack} />}
        </>
      }
    />
  );
};
