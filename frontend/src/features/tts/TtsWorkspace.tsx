import React, { useEffect, useState } from "react";
import { Volume2 } from "lucide-react";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileList } from "../../components/workflow/FileList";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { downloadAuthorizedFile, ensureToken, uploadFormWithProgress } from "../../services/apiClient";
import type { AIJobResponse } from "../../types/ai";

interface Props {
  onEmit: (type: any, payload?: Record<string, any>) => void;
  onBack: () => void;
}

const TTS_LANGUAGES = [
  { code: "en", label: "English" },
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
];

export const TtsWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [text, setText] = useState("");
  const [language, setLanguage] = useState("en");
  const [slow, setSlow] = useState(false);
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [job, setJob] = useState<AIJobResponse | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      if (audioUrl) URL.revokeObjectURL(audioUrl);
    };
  }, [audioUrl]);

  const handleSynthesize = async () => {
    if (!files.length && !text.trim()) return;
    setPhase("processing");
    setUploadPct(0);
    setError("");
    if (audioUrl) {
      URL.revokeObjectURL(audioUrl);
      setAudioUrl(null);
    }
    onEmit("PROCESSING_STARTED", { feature: "tts" });

    try {
      const form = new FormData();
      if (files.length) form.append("file", files[0]);
      if (text.trim()) form.append("text", text.trim());
      form.append("language", language);
      form.append("slow", String(slow));
      const res = await uploadFormWithProgress<AIJobResponse>("/api/v1/tts/synthesize", form, {
        onUploadProgress: (p) => setUploadPct(p),
      });
      setJob(res);
      if (res.download_url) {
        const token = await ensureToken();
        const audioRes = await fetch(
          res.download_url,
          token ? { headers: { Authorization: `Bearer ${token}` } } : undefined
        );
        if (audioRes.ok) {
          setAudioUrl(URL.createObjectURL(await audioRes.blob()));
        }
      }
      setPhase("result");
      onEmit("PROCESSING_COMPLETED", { feature: "tts", jobId: res.job_id });
    } catch (err: any) {
      setError(err?.message || "Text-to-Speech failed");
      setPhase("error");
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Text-to-Speech (Google Open Source)"
      toolDescription="Convert uploaded documents or text into spoken MP3 audio in English and Indian languages."
      onBackToHome={onBack}
      centerContent={
        <div className="space-y-4">
          {files.length === 0 ? (
            <FileUploadZone
              accept=".pdf,.docx,.png,.jpg,.jpeg,.tiff"
              formatsLabel="PDF, DOCX, Images, or Paste Text"
              title="Select a document (optional)"
              onFilesSelected={(f) => {
                setFiles(f);
                setPhase("configure");
              }}
            />
          ) : (
            <FileList files={files} onRemove={() => setFiles([])} />
          )}
          <textarea
            rows={4}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Or paste text here to convert to spoken MP3 audio…"
            className="w-full rounded-2xl border border-slate-200 bg-white p-4 text-sm outline-none focus:border-blue-500 dark:border-slate-800 dark:bg-slate-900"
          />
        </div>
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Audio Settings</h3>
          <label className="block text-xs font-medium">
            Voice Language
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              {TTS_LANGUAGES.map((l) => (
                <option key={l.code} value={l.code}>{l.label}</option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2 text-xs font-medium">
            <input type="checkbox" checked={slow} onChange={(e) => setSlow(e.target.checked)} />
            Slower narration speed
          </label>
          <button
            type="button"
            disabled={(!files.length && !text.trim()) || phase === "processing"}
            onClick={handleSynthesize}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Volume2 className="h-4 w-4" /> Generate MP3 Audio
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Validating text / document", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Synthesizing speech (gTTS)", state: uploadPct === 100 ? "active" : "pending" },
                { id: "3", label: "Preparing MP3 audio stream", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={null}
              currentOperation="Generating spoken audio…"
            />
          )}
          {phase === "result" && job?.result && (
            <ResultPanel
              title={`Audio Ready (${job.result.language_name})`}
              originalFilename={files[0]?.name || "Text Input"}
              outputFilename={job.download_filename}
              onDownload={
                job.download_url
                  ? () => downloadAuthorizedFile(job.download_url!, job.download_filename || "speech.mp3")
                  : undefined
              }
              onProcessAnother={() => {
                setFiles([]);
                setText("");
                setJob(null);
                setPhase("configure");
              }}
              onBackToTools={onBack}
            >
              {audioUrl && <audio controls src={audioUrl} className="w-full" />}
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleSynthesize} onBack={onBack} />}
        </>
      }
    />
  );
};
