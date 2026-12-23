import React, { useState } from "react";
import { Loader2, MessageSquareText, Send, Trash2 } from "lucide-react";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileList } from "../../components/workflow/FileList";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { askQuery, uploadFormWithProgress } from "../../services/apiClient";
import type { AskTurn } from "../../types/ai";

interface Props {
  onEmit: (type: any, payload?: Record<string, any>) => void;
  onBack: () => void;
}

export const AskWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [docInfo, setDocInfo] = useState<{ documents: string[]; total_pages: number } | null>(null);
  const [turns, setTurns] = useState<AskTurn[]>([]);
  const [question, setQuestion] = useState("");
  const [indexing, setIndexing] = useState(false);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleUploadAndIndex = async () => {
    if (!files.length) return;
    setIndexing(true);
    setUploadPct(0);
    setError(null);
    onEmit("PROCESSING_STARTED", { feature: "ask", count: files.length });

    try {
      const form = new FormData();
      files.forEach((f) => form.append("files", f));
      const res: any = await uploadFormWithProgress("/api/v1/ask/index", form, {
        onUploadProgress: (p) => setUploadPct(p),
      });
      setJobId(res.job_id);
      setDocInfo({ documents: res.documents, total_pages: res.total_pages });
      setTurns([]);
      onEmit("PROCESSING_COMPLETED", { feature: "ask", jobId: res.job_id });
    } catch (err: any) {
      setError(err?.message || "Could not index document(s)");
    } finally {
      setIndexing(false);
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!jobId || !question.trim() || asking) return;
    const q = question.trim();
    setQuestion("");
    const nextTurns: AskTurn[] = [...turns, { role: "user", content: q }];
    setTurns(nextTurns);
    setAsking(true);
    setError(null);

    try {
      const res = await askQuery(jobId, q, turns);
      setTurns([...nextTurns, { role: "assistant", content: res.answer, citations: res.citations }]);
    } catch (err: any) {
      setError(err?.message || "Query failed");
    } finally {
      setAsking(false);
    }
  };

  const handleClear = () => {
    setFiles([]);
    setJobId(null);
    setDocInfo(null);
    setTurns([]);
    setError(null);
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Ask My Documents"
      toolDescription="Upload 1–5 documents and ask questions in an interactive Q&A session with page citations."
      onBackToHome={onBack}
      centerContent={
        files.length === 0 ? (
          <FileUploadZone
            multiple
            accept=".pdf,.docx,.png,.jpg,.jpeg,.tiff"
            formatsLabel="PDF, DOCX, Images (1–5 files)"
            title="Select document(s) to chat with"
            onFilesSelected={(f) => setFiles(f.slice(0, 5))}
          />
        ) : (
          <FileList
            files={files}
            allowAddMore={files.length < 5}
            onAddMore={(m) => setFiles((p) => [...p, ...m].slice(0, 5))}
            onRemove={(idx) => setFiles((p) => p.filter((_, i) => i !== idx))}
          />
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Document Q&A Session</h3>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Documents and Q&A turns live only for this temporary session and are automatically purged.
          </p>
          <button
            type="button"
            disabled={!files.length || indexing}
            onClick={handleUploadAndIndex}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {indexing ? <Loader2 className="h-4 w-4 animate-spin" /> : <MessageSquareText className="h-4 w-4" />}
            {indexing ? "Preparing Document…" : "Load Document(s) for Q&A"}
          </button>
          {jobId && (
            <button
              type="button"
              onClick={handleClear}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
            >
              <Trash2 className="h-3.5 w-3.5" /> Clear Session
            </button>
          )}
        </div>
      }
      bottomContent={
        <>
          {indexing && (
            <ProcessingTimeline
              title="Indexing Document(s)"
              stages={[
                { id: "1", label: "Uploading document(s)", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Parsing pages & building chunks", state: uploadPct === 100 ? "active" : "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={null}
              currentOperation="Preparing searchable excerpts…"
            />
          )}
          {error && <ErrorPanel message={error} onRetry={handleUploadAndIndex} onBack={onBack} />}
          {jobId && docInfo && (
            <div className="flex flex-col rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="border-b border-slate-200 px-5 py-3 text-xs text-slate-500 dark:border-slate-800">
                Active Documents: <strong className="text-slate-800 dark:text-slate-200">{docInfo.documents.join(", ")}</strong> ({docInfo.total_pages} pages)
              </div>

              <div className="max-h-[420px] min-h-[220px] space-y-3 overflow-y-auto p-5">
                {turns.length === 0 && (
                  <p className="text-center text-xs text-slate-400">
                    Ask any question about the uploaded document(s). Answers include page citations.
                  </p>
                )}
                {turns.map((turn, i) => (
                  <div
                    key={i}
                    className={`rounded-xl p-3.5 text-sm ${
                      turn.role === "user"
                        ? "ml-auto max-w-[80%] bg-blue-600 text-white"
                        : "mr-auto max-w-[88%] bg-slate-100 text-slate-900 dark:bg-slate-800 dark:text-slate-100"
                    }`}
                  >
                    <p className="whitespace-pre-wrap">{turn.content}</p>
                    {turn.citations && turn.citations.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5 border-t border-slate-200/60 pt-2 text-[11px] text-slate-500 dark:border-slate-700">
                        {turn.citations.map((c, ci) => (
                          <span key={ci} className="rounded bg-white px-2 py-0.5 dark:bg-slate-900">
                            {c.filename} · p.{c.page}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
                {asking && (
                  <div className="inline-flex items-center gap-2 rounded-xl bg-slate-100 px-3 py-2 text-xs text-slate-500 dark:bg-slate-800">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" /> Analyzing document…
                  </div>
                )}
              </div>

              <form onSubmit={handleSend} className="flex gap-2 border-t border-slate-200 p-3 dark:border-slate-800">
                <input
                  type="text"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder="Ask a question about your uploaded document…"
                  className="flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-800"
                />
                <button
                  type="submit"
                  disabled={!question.trim() || asking}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" /> Ask
                </button>
              </form>
            </div>
          )}
        </>
      }
    />
  );
};
