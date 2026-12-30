import React, { useEffect, useState } from "react";
import { Lock, ShieldCheck, Unlock } from "lucide-react";
import { PasswordInput } from "../../components/pdf/PasswordInput";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileList } from "../../components/workflow/FileList";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { OutputPreviewPanel, type PreviewTarget } from "../../components/workflow/OutputPreviewPanel";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { inspectFile, runPdfJob, type PdfJobStatus } from "../../services/pdfApi";

interface Props {
  mode: "protect" | "unlock";
  initialFile?: File | null;
  onBack: () => void;
}

export const ProtectUnlockWorkspace: React.FC<Props> = ({ mode, initialFile, onBack }) => {
  const [file, setFile] = useState<File | null>(initialFile || null);
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [isEncrypted, setIsEncrypted] = useState<boolean | null>(null);
  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [backendPct, setBackendPct] = useState<number | null>(null);
  const [job, setJob] = useState<PdfJobStatus | null>(null);
  const [error, setError] = useState("");
  const [resultPreview, setResultPreview] = useState<PreviewTarget | null>(null);

  useEffect(() => {
    if (!file) {
      setIsEncrypted(null);
      return;
    }
    inspectFile(file, 48)
      .then((info) => setIsEncrypted(Boolean(info.encrypted)))
      .catch(() => setIsEncrypted(null));
  }, [file]);

  const mismatch = mode === "protect" && confirmPassword.length > 0 && password !== confirmPassword;
  const canSubmit =
    Boolean(file) &&
    password.length > 0 &&
    (mode === "unlock" || (confirmPassword === password && password.length >= 4));

  const handleSubmit = async () => {
    if (!file || !canSubmit) return;
    setPhase("processing");
    setUploadPct(0);
    setBackendPct(null);
    setError("");
    try {
      const form = new FormData();
      form.append("files", file);
      form.append("password", password);
      const done = await runPdfJob(mode, form, {
        onUploadProgress: setUploadPct,
        onBackendProgress: setBackendPct,
      });
      // Immediately clear sensitive password fields from memory
      setPassword("");
      setConfirmPassword("");
      setJob(done);
      setPhase("result");
    } catch (err: any) {
      setPassword("");
      setConfirmPassword("");
      setError(err?.message || (mode === "unlock" ? "Incorrect password or unreadable PDF." : "Could not protect PDF."));
      setPhase("error");
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="FMS Tools"
      toolTitle={mode === "protect" ? "Protect PDF" : "Unlock PDF"}
      toolDescription={
        mode === "protect"
          ? "Encrypt your PDF with AES-256 password protection. Passwords are never stored or logged."
          : "Remove password protection from an authorized PDF using the document password."
      }
      onBackToHome={onBack}
      centerContent={
        !file ? (
          <FileUploadZone
            accept="application/pdf"
            formatsLabel="PDF"
            title={mode === "protect" ? "Select a PDF to encrypt" : "Select a password-protected PDF"}
            onFilesSelected={(f) => {
              setFile(f[0]);
              setPhase("configure");
            }}
          />
        ) : (
          <div className="space-y-3">
            <FileList files={[file]} onRemove={() => setFile(null)} />
            {mode === "unlock" && isEncrypted !== null && (
              <div
                className={`rounded-xl px-4 py-2.5 text-xs font-medium ${
                  isEncrypted
                    ? "bg-amber-50 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200"
                    : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                }`}
              >
                {isEncrypted
                  ? "Password protection detected. Enter the authorized password to unlock this PDF."
                  : "This PDF does not appear to require a password."}
              </div>
            )}
          </div>
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">{mode === "protect" ? "Encryption Settings" : "Authorization"}</h3>
          <PasswordInput
            label={mode === "protect" ? "Set Password" : "Document Password"}
            value={password}
            onChange={setPassword}
            showStrength={mode === "protect"}
            placeholder="Enter password"
          />
          {mode === "protect" && (
            <PasswordInput
              label="Confirm Password"
              value={confirmPassword}
              onChange={setConfirmPassword}
              placeholder="Re-enter password"
              error={mismatch ? "Passwords do not match" : undefined}
            />
          )}
          <div className="flex items-start gap-2 rounded-xl bg-slate-50 p-3 text-[11px] text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
            <span>
              {mode === "protect"
                ? "Uses AES-256 PDF encryption. Passwords are cleared from memory immediately after encryption."
                : "Only unlocks documents when the correct authorized password is supplied."}
            </span>
          </div>
          <button
            type="button"
            disabled={!canSubmit || phase === "processing"}
            onClick={handleSubmit}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {mode === "protect" ? <Lock className="h-4 w-4" /> : <Unlock className="h-4 w-4" />}
            {mode === "protect" ? "Protect PDF" : "Unlock PDF"}
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading PDF", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: mode === "protect" ? "Encrypting with AES-256" : "Verifying password & decrypting", state: backendPct && backendPct >= 40 ? "active" : "pending" },
                { id: "3", label: "Clearing temporary credentials", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={backendPct}
              currentOperation={mode === "protect" ? "Encrypting PDF…" : "Unlocking PDF…"}
            />
          )}
          {phase === "result" && job?.download_url && (
            <ResultPanel
              title={mode === "protect" ? "PDF encrypted successfully." : "PDF unlocked successfully."}
              originalFilename={file?.name}
              originalSizeBytes={job.original_bytes}
              outputFilename={job.result_names?.[0]}
              processedSizeBytes={job.result_bytes}
              downloadHref={job.download_url}
              onPreview={
                mode === "protect"
                  ? undefined
                  : () =>
                      setResultPreview((prev) =>
                        prev
                          ? null
                          : {
                              previewUrl: `/api/v1/jobs/${job.id}/preview`,
                              downloadUrl: job.download_url,
                              resultNames: job.result_names,
                              resultTypes: job.result_types,
                              itemUrls: job.item_urls,
                              isEncryptedPdf: false,
                            }
                      )
              }
              onProcessAnother={() => {
                setResultPreview(null);
                setFile(null);
                setPhase("configure");
              }}
              onBackToTools={onBack}
            >
              <OutputPreviewPanel target={resultPreview} />
            </ResultPanel>
          )}
          {phase === "error" && <ErrorPanel message={error} onRetry={handleSubmit} onBack={onBack} />}
        </>
      }
    />
  );
};
