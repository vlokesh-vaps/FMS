import React, { useState } from "react";
import { Download, FilePlus2, Loader2 } from "lucide-react";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { downloadAuthorizedFile, postJson } from "../../services/apiClient";
import type { AIJobResponse } from "../../types/ai";

interface Props {
  onEmit: (type: any, payload?: Record<string, any>) => void;
  onBack: () => void;
}

const DOC_TYPES = [
  { id: "letter", label: "Official Letter" },
  { id: "notice", label: "Official Notice" },
  { id: "circular", label: "Circular" },
  { id: "report", label: "Business Report" },
  { id: "minutes", label: "Meeting Minutes" },
  { id: "hr", label: "HR Document" },
  { id: "policy", label: "Agreement / Policy" },
];

export const GenerationWorkspace: React.FC<Props> = ({ onEmit, onBack }) => {
  const [documentType, setDocumentType] = useState("letter");
  const [templateName, setTemplateName] = useState("standard");
  const [tone, setTone] = useState("formal");
  const [instructions, setInstructions] = useState("");
  const [contextDetails, setContextDetails] = useState("");
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [error, setError] = useState("");
  const [title, setTitle] = useState("");
  const [draftContent, setDraftContent] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [exporting, setExporting] = useState(false);

  const handleGenerate = async () => {
    if (instructions.trim().length < 5) {
      setPhase("error");
      setError("Please enter clear instructions (at least 5 characters) for the document.");
      return;
    }
    setPhase("processing");
    setError("");
    onEmit("PROCESSING_STARTED", { feature: "generation" });

    try {
      const res = await postJson<AIJobResponse>("/api/v1/generation/create", {
        document_type: documentType,
        instructions: instructions.trim(),
        template_name: templateName,
        tone,
        context_details: contextDetails.trim(),
      });
      setTitle(res.result?.title || "Generated Document");
      setDraftContent(res.result?.content || "");
      setWarnings(res.warnings || []);
      setPhase("result");
      onEmit("DOCUMENT_GENERATED", { feature: "generation", jobId: res.job_id });
    } catch (err: any) {
      setPhase("error");
      setError(err?.message || "Document generation failed.");
    }
  };

  const handleExport = async (format: "docx" | "pdf") => {
    setExporting(true);
    try {
      const res = await postJson<AIJobResponse>("/api/v1/generation/export", {
        title: title || "Generated Document",
        content: draftContent,
        output_format: format,
      });
      if (res.download_url) {
        await downloadAuthorizedFile(res.download_url, res.download_filename || `generated.${format}`);
      }
    } catch (err: any) {
      setError(err?.message || "Export failed.");
    } finally {
      setExporting(false);
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="AI Intelligence"
      toolTitle="AI Document Generation"
      toolDescription="Draft letters, notices, circulars, reports, minutes, HR docs & policies with live editing and DOCX/PDF export."
      onBackToHome={onBack}
      centerContent={
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-200">
            Document Instructions
            <textarea
              rows={4}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="Describe the purpose, key points, and audience of the document…"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-800"
            />
          </label>
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-200">
            Factual Context / Details (Optional — AI will not fabricate missing company info or signatures)
            <textarea
              rows={3}
              value={contextDetails}
              onChange={(e) => setContextDetails(e.target.value)}
              placeholder="Add verified dates, names, reference numbers, or bullet points…"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-800"
            />
          </label>
        </div>
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Generation Settings</h3>
          <label className="block text-xs font-medium">
            Document Type
            <select
              value={documentType}
              onChange={(e) => setDocumentType(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              {DOC_TYPES.map((d) => (
                <option key={d.id} value={d.id}>{d.label}</option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-medium">
            Template Style
            <select
              value={templateName}
              onChange={(e) => setTemplateName(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="standard">Standard Institutional</option>
              <option value="executive">Executive Brief</option>
              <option value="structured">Structured Sections</option>
            </select>
          </label>
          <label className="block text-xs font-medium">
            Writing Tone
            <select
              value={tone}
              onChange={(e) => setTone(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="formal">Formal</option>
              <option value="professional">Professional</option>
              <option value="business">Business</option>
            </select>
          </label>
          <button
            type="button"
            disabled={instructions.trim().length < 5 || phase === "processing"}
            onClick={handleGenerate}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {phase === "processing" ? <Loader2 className="h-4 w-4 animate-spin" /> : <FilePlus2 className="h-4 w-4" />}
            Generate Document
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              title="Generating Document Draft"
              stages={[
                { id: "1", label: "Validating instructions & template", state: "completed" },
                { id: "2", label: "Drafting structured content with AI", state: "active" },
                { id: "3", label: "Preparing editable preview", state: "pending" },
              ]}
              uploadProgress={100}
              backendProgress={null}
              currentOperation="Drafting document…"
            />
          )}
          {phase === "result" && (
            <ResultPanel
              title="Draft ready — review & edit before export"
              warnings={warnings}
              onProcessAnother={() => {
                setInstructions("");
                setContextDetails("");
                setDraftContent("");
                setPhase("configure");
              }}
              onBackToTools={onBack}
            >
              <div className="space-y-3">
                <input
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm font-bold dark:border-slate-700 dark:bg-slate-800"
                />
                <textarea
                  rows={10}
                  value={draftContent}
                  onChange={(e) => setDraftContent(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 p-3 font-mono text-xs leading-relaxed dark:border-slate-700 dark:bg-slate-800"
                />
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={exporting}
                    onClick={() => handleExport("docx")}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700"
                  >
                    <Download className="h-3.5 w-3.5" /> Export DOCX
                  </button>
                  <button
                    type="button"
                    disabled={exporting}
                    onClick={() => handleExport("pdf")}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                  >
                    <Download className="h-3.5 w-3.5" /> Export PDF
                  </button>
                </div>
              </div>
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleGenerate} onBack={onBack} />}
        </>
      }
    />
  );
};
