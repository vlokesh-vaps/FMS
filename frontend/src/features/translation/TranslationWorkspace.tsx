import React, { useState } from "react";
import { Languages } from "lucide-react";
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

const INDIAN_LANGUAGES = [
  { code: "hi", label: "Hindi (हिन्दी)" },
  { code: "ta", label: "Tamil (தமிழ்)" },
  { code: "te", label: "Telugu (తెలుగు)" },
  { code: "kn", label: "Kannada (ಕನ್ನಡ)" },
  { code: "ml", label: "Malayalam (മലയാളം)" },
  { code: "bn", label: "Bengali (বাংলা)" },
  { code: "mr", label: "Marathi (मराठी)" },
  { code: "gu", label: "Gujarati (ગુજરાતી)" },
  { code: "pa", label: "Punjabi (ਪੰਜਾਬੀ)" },
  { code: "ur", label: "Urdu (اردو)" },
  { code: "or", label: "Odia (ଓଡ଼ିଆ)" },
  { code: "as", label: "Assamese (অসমীয়া)" },
  { code: "en", label: "English" },
];

export const TranslationWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [sourceLang, setSourceLang] = useState("auto");
  const [targetLang, setTargetLang] = useState("hi");
  const [provider, setProvider] = useState("auto");
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [job, setJob] = useState<AIJobResponse | null>(null);

  const handleTranslate = async () => {
    if (!files.length) return;
    setPhase("processing");
    setUploadPct(0);
    setError("");
    onEmit("PROCESSING_STARTED", { feature: "translation", targetLang });

    try {
      const form = new FormData();
      form.append("file", files[0]);
      form.append("source_language", sourceLang);
      form.append("target_language", targetLang);
      form.append("provider", provider);
      const res = await uploadFormWithProgress<AIJobResponse>("/api/v1/translation/translate", form, {
        onUploadProgress: (p) => setUploadPct(p),
      });
      setJob(res);
      setPhase("result");
      onEmit("PROCESSING_COMPLETED", { feature: "translation", jobId: res.job_id });
    } catch (err: any) {
      setError(err?.message || "Translation failed");
      setPhase("error");
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Document Translation (Indian Languages)"
      toolDescription="Translate DOCX documents into Indian languages while preserving paragraphs and tables."
      onBackToHome={onBack}
      centerContent={
        files.length === 0 ? (
          <FileUploadZone
            accept=".docx"
            formatsLabel="DOCX Only"
            title="Select a DOCX file to translate"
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
          <h3 className="text-sm font-bold">Translation Settings</h3>
          <label className="block text-xs font-medium">
            Source Language
            <select
              value={sourceLang}
              onChange={(e) => setSourceLang(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="auto">Auto-detect</option>
              {INDIAN_LANGUAGES.map((l) => (
                <option key={l.code} value={l.code}>{l.label}</option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-medium">
            Target Indian Language
            <select
              value={targetLang}
              onChange={(e) => setTargetLang(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              {INDIAN_LANGUAGES.map((l) => (
                <option key={l.code} value={l.code}>{l.label}</option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-medium">
            Translation Engine
            <select
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="auto">Auto (Azure / Google)</option>
              <option value="azure">Azure Translator (Central India)</option>
              <option value="google">Google Open Source</option>
            </select>
          </label>
          <button
            type="button"
            disabled={!files.length || phase === "processing"}
            onClick={handleTranslate}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Languages className="h-4 w-4" /> Translate DOCX
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading DOCX", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Parsing paragraphs & tables", state: uploadPct === 100 ? "active" : "pending" },
                { id: "3", label: "Translating content", state: "pending" },
                { id: "4", label: "Rebuilding formatted DOCX", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={null}
              currentOperation="Translating document…"
            />
          )}
          {phase === "result" && job?.result && (
            <ResultPanel
              title={`Translated to ${job.result.target_language_name}`}
              originalFilename={files[0]?.name}
              originalSizeBytes={files[0]?.size}
              outputFilename={job.download_filename}
              warnings={job.warnings}
              onDownload={
                job.download_url
                  ? () => downloadAuthorizedFile(job.download_url!, job.download_filename || "translated.docx")
                  : undefined
              }
              onProcessAnother={() => {
                setFiles([]);
                setJob(null);
                setPhase("configure");
              }}
              onBackToTools={onBack}
            >
              {Array.isArray(job.result.preview) && job.result.preview.length > 0 && (
                <div className="space-y-2">
                  {job.result.preview.map((item: any, idx: number) => (
                    <div key={idx} className="grid gap-2 rounded-xl border border-slate-200 p-3 text-xs sm:grid-cols-2 dark:border-slate-800">
                      <p className="text-slate-500">{item.original}</p>
                      <p className="font-medium text-slate-900 dark:text-slate-100">{item.translated}</p>
                    </div>
                  ))}
                </div>
              )}
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleTranslate} onBack={onBack} />}
        </>
      }
    />
  );
};
