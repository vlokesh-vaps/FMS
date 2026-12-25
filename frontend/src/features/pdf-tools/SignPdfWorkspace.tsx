import React, { useEffect, useRef, useState } from "react";
import { Eraser, PenTool } from "lucide-react";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { OutputPreviewPanel, type PreviewTarget } from "../../components/workflow/OutputPreviewPanel";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { fetchResultAsFile, renderPdfPage, runPdfJob, type PdfJobStatus } from "../../services/pdfApi";

interface Props {
  initialFile?: File | null;
  onBack: () => void;
  onChain?: (toolId: string, file: File) => void;
}

export const SignPdfWorkspace: React.FC<Props> = ({ initialFile, onBack, onChain }) => {
  const [file, setFile] = useState<File | null>(initialFile || null);
  const [page, setPage] = useState(1);
  const [pageRender, setPageRender] = useState<{ page_count: number; width: number; height: number; image: string } | null>(null);
  const [mode, setMode] = useState<"draw" | "type" | "upload">("draw");
  const [typedText, setTypedText] = useState("Authorized Signatory");
  const [sigImage, setSigImage] = useState<string>("");
  const [pos, setPos] = useState<{ x: number; y: number; w: number; h: number }>({ x: 340, y: 660, w: 170, h: 55 });

  // Canvas draw state
  const padRef = useRef<HTMLCanvasElement | null>(null);
  const [drawing, setDrawing] = useState(false);
  const pageBoxRef = useRef<HTMLDivElement | null>(null);

  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [resultPreview, setResultPreview] = useState<PreviewTarget | null>(null);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [backendPct, setBackendPct] = useState<number | null>(null);
  const [job, setJob] = useState<PdfJobStatus | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!file) return;
    renderPdfPage(file, page, 120)
      .then((r) => setPageRender(r))
      .catch((err) => {
        setError(err?.message || "Could not render PDF page");
        setPhase("error");
      });
  }, [file, page]);

  const clearPad = () => {
    const c = padRef.current;
    if (!c) return;
    const ctx = c.getContext("2d");
    ctx?.clearRect(0, 0, c.width, c.height);
    setSigImage("");
  };

  const capturePad = () => {
    const c = padRef.current;
    if (!c) return;
    setSigImage(c.toDataURL("image/png"));
  };

  const handlePadDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const c = padRef.current;
    const ctx = c?.getContext("2d");
    if (!c || !ctx) return;
    const rect = c.getBoundingClientRect();
    ctx.strokeStyle = "#1e3a8a";
    ctx.lineWidth = 2.5;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(e.clientX - rect.left, e.clientY - rect.top);
    setDrawing(true);
  };

  const handlePadMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!drawing) return;
    const c = padRef.current;
    const ctx = c?.getContext("2d");
    if (!c || !ctx) return;
    const rect = c.getBoundingClientRect();
    ctx.lineTo(e.clientX - rect.left, e.clientY - rect.top);
    ctx.stroke();
  };

  const handlePadUp = () => {
    if (!drawing) return;
    setDrawing(false);
    capturePad();
  };

  const handleUploadSig = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => setSigImage(String(reader.result));
    reader.readAsDataURL(f);
  };

  const handlePageClick = (e: React.MouseEvent) => {
    if (!pageBoxRef.current || !pageRender) return;
    const rect = pageBoxRef.current.getBoundingClientRect();
    const x = Math.round(((e.clientX - rect.left) / rect.width) * pageRender.width - pos.w / 2);
    const y = Math.round(((e.clientY - rect.top) / rect.height) * pageRender.height - pos.h / 2);
    setPos((p) => ({ ...p, x: Math.max(0, x), y: Math.max(0, y) }));
  };

  const handleApply = async () => {
    if (!file) return;
    if (mode !== "type" && !sigImage) {
      setError("Please draw or upload a signature first.");
      setPhase("error");
      return;
    }
    setPhase("processing");
    setUploadPct(0);
    setBackendPct(null);
    setError("");
    try {
      const action =
        mode === "type"
          ? { type: "signature", page, x: pos.x, y: pos.y + 24, value: typedText, font_size: 18, italic: true, color: "#1e3a8a" }
          : { type: "image", page, x: pos.x, y: pos.y, x2: pos.x + pos.w, y2: pos.y + pos.h, data: sigImage };

      const form = new FormData();
      form.append("files", file);
      form.append("actions", JSON.stringify([action]));
      const done = await runPdfJob("sign", form, {
        onUploadProgress: setUploadPct,
        onBackendProgress: setBackendPct,
      });
      setJob(done);
      setPhase("result");
    } catch (err: any) {
      setError(err?.message || "Could not sign PDF");
      setPhase("error");
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="FMS Tools"
      toolTitle="Sign PDF"
      toolDescription="Draw, type, or upload a visual signature and place it anywhere on your PDF."
      onBackToHome={onBack}
      centerContent={
        !file ? (
          <FileUploadZone
            accept="application/pdf"
            formatsLabel="PDF"
            title="Select a PDF to sign"
            onFilesSelected={(f) => {
              setFile(f[0]);
              setPhase("configure");
            }}
          />
        ) : (
          <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-slate-500">Click anywhere on the page to place signature</span>
              {pageRender && pageRender.page_count > 1 && (
                <div className="flex items-center gap-2">
                  <button type="button" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} className="rounded border px-2 py-0.5 disabled:opacity-40">Prev</button>
                  <span>Page {page} / {pageRender.page_count}</span>
                  <button type="button" disabled={page >= pageRender.page_count} onClick={() => setPage((p) => p + 1)} className="rounded border px-2 py-0.5 disabled:opacity-40">Next</button>
                </div>
              )}
            </div>

            {pageRender && (
              <div
                ref={pageBoxRef}
                onClick={handlePageClick}
                className="relative mx-auto max-w-[460px] cursor-crosshair overflow-hidden rounded-xl border border-slate-200 bg-white shadow"
              >
                <img src={pageRender.image} alt="PDF Page" className="w-full" />
                <div
                  style={{
                    left: `${(pos.x / pageRender.width) * 100}%`,
                    top: `${(pos.y / pageRender.height) * 100}%`,
                    width: `${(pos.w / pageRender.width) * 100}%`,
                    height: `${(pos.h / pageRender.height) * 100}%`,
                  }}
                  className="pointer-events-none absolute flex items-center justify-center rounded border-2 border-dashed border-blue-600 bg-blue-50/40"
                >
                  {mode === "type" ? (
                    <span className="font-serif text-sm italic text-blue-900">{typedText}</span>
                  ) : sigImage ? (
                    <img src={sigImage} alt="Signature" className="max-h-full max-w-full object-contain" />
                  ) : (
                    <span className="text-[10px] font-semibold text-blue-700">Signature Here</span>
                  )}
                </div>
              </div>
            )}
          </div>
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Signature Pad</h3>
          <div className="grid grid-cols-3 gap-1 rounded-xl bg-slate-100 p-1 text-xs font-semibold dark:bg-slate-800">
            {(["draw", "type", "upload"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`rounded-lg py-1.5 capitalize ${mode === m ? "bg-white text-blue-600 shadow-sm dark:bg-slate-900" : "text-slate-500"}`}
              >
                {m}
              </button>
            ))}
          </div>

          {mode === "draw" && (
            <div className="space-y-2">
              <canvas
                ref={padRef}
                width={260}
                height={110}
                onMouseDown={handlePadDown}
                onMouseMove={handlePadMove}
                onMouseUp={handlePadUp}
                onMouseLeave={handlePadUp}
                className="w-full cursor-crosshair rounded-xl border border-slate-300 bg-white"
              />
              <button type="button" onClick={clearPad} className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-rose-600">
                <Eraser className="h-3.5 w-3.5" /> Clear signature
              </button>
            </div>
          )}

          {mode === "type" && (
            <label className="block text-xs font-medium">
              Signature Text
              <input value={typedText} onChange={(e) => setTypedText(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 font-serif text-sm italic dark:border-slate-700 dark:bg-slate-800" />
            </label>
          )}

          {mode === "upload" && (
            <input type="file" accept="image/png,image/jpeg" onChange={handleUploadSig} className="block w-full text-xs" />
          )}

          <label className="block text-xs font-medium">
            Signature Size ({pos.w}px wide)
            <input
              type="range"
              min={80}
              max={280}
              value={pos.w}
              onChange={(e) => {
                const w = Number(e.target.value);
                setPos((p) => ({ ...p, w, h: Math.round(w * 0.34) }));
              }}
              className="mt-1 w-full"
            />
          </label>

          <p className="rounded-xl bg-amber-50 p-2.5 text-[11px] text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
            Note: Places a visual electronic signature on the PDF (not a cryptographic CA/PKI digital certificate).
          </p>

          <button
            type="button"
            disabled={!file || phase === "processing"}
            onClick={handleApply}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <PenTool className="h-4 w-4" /> Apply Signature
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading PDF & signature", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Embedding signature on page", state: backendPct && backendPct >= 50 ? "active" : "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={backendPct}
              currentOperation="Applying signature…"
            />
          )}
          {phase === "result" && job?.download_url && (
            <ResultPanel
              originalFilename={file?.name}
              originalSizeBytes={job.original_bytes}
              outputFilename={job.result_names?.[0] || "signed.pdf"}
              processedSizeBytes={job.result_bytes}
              downloadHref={job.download_url}
              onPreview={() =>
                setResultPreview((prev) =>
                  prev
                    ? null
                    : {
                        previewUrl: `/api/v1/jobs/${job.id}/preview`,
                        downloadUrl: job.download_url,
                        resultNames: job.result_names,
                        resultTypes: job.result_types,
                        itemUrls: job.item_urls,
                      }
                )
              }
              chainOptions={[{ toolId: "protect", label: "Protect PDF" }]}
              onChainToTool={async (nextTool) => {
                if (!onChain || !job.download_url) return;
                onChain(nextTool, await fetchResultAsFile(job.download_url, job.result_names?.[0] || "signed.pdf"));
              }}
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
          {phase === "error" && <ErrorPanel message={error} onRetry={handleApply} onBack={onBack} />}
        </>
      }
    />
  );
};
