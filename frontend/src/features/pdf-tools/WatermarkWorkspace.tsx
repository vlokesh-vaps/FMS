import React, { useEffect, useState } from "react";
import { Stamp } from "lucide-react";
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

export const WatermarkWorkspace: React.FC<Props> = ({ initialFile, onBack, onChain }) => {
  const [file, setFile] = useState<File | null>(initialFile || null);
  const [previewImg, setPreviewImg] = useState("");
  const [wmType, setWmType] = useState<"text" | "image">("text");
  const [text, setText] = useState("CONFIDENTIAL");
  const [wmImage, setWmImage] = useState("");
  const [fontSize, setFontSize] = useState(44);
  const [color, setColor] = useState("#3b4d6b");
  const [opacity, setOpacity] = useState(0.25);
  const [rotation, setRotation] = useState(45);
  const [position, setPosition] = useState("center");
  const [ranges, setRanges] = useState("");

  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [resultPreview, setResultPreview] = useState<PreviewTarget | null>(null);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [backendPct, setBackendPct] = useState<number | null>(null);
  const [job, setJob] = useState<PdfJobStatus | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!file) return;
    renderPdfPage(file, 1, 100)
      .then((r) => setPreviewImg(r.image))
      .catch(() => {});
  }, [file]);

  const handleImageSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    const r = new FileReader();
    r.onload = () => setWmImage(String(r.result));
    r.readAsDataURL(f);
  };

  const canApply =
    Boolean(file) &&
    phase !== "processing" &&
    (wmType === "text" ? text.trim().length > 0 : Boolean(wmImage));

  const handleApply = async () => {
    if (!file) return;
    if (wmType === "text" && !text.trim()) {
      setError("Please enter watermark text before applying.");
      setPhase("error");
      return;
    }
    if (wmType === "image" && !wmImage) {
      setError("Please upload a watermark image (PNG or JPG) before applying.");
      setPhase("error");
      return;
    }
    setPhase("processing");
    setUploadPct(0);
    setBackendPct(null);
    setError("");
    try {
      const form = new FormData();
      form.append("files", file);
      form.append("watermark_text", wmType === "text" ? text : "");
      form.append("watermark_image", wmType === "image" ? wmImage : "");
      form.append("watermark_opacity", String(opacity));
      form.append("watermark_color", color);
      form.append("watermark_rotation", String(rotation));
      form.append("watermark_position", position);
      form.append("watermark_font_size", String(fontSize));
      if (ranges.trim()) form.append("ranges", ranges.trim());

      const done = await runPdfJob("watermark", form, {
        onUploadProgress: setUploadPct,
        onBackendProgress: setBackendPct,
      });
      setJob(done);
      setPhase("result");
    } catch (err: any) {
      setError(err?.message || "Could not apply watermark");
      setPhase("error");
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="FMS Tools"
      toolTitle="Watermark PDF"
      toolDescription="Stamp a text or image watermark with custom opacity, rotation, position, and live preview."
      onBackToHome={onBack}
      centerContent={
        !file ? (
          <FileUploadZone
            accept="application/pdf"
            formatsLabel="PDF"
            title="Select a PDF to watermark"
            onFilesSelected={(f) => {
              setFile(f[0]);
              setPhase("configure");
            }}
          />
        ) : (
          <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <p className="mb-2 text-xs font-semibold text-slate-500">Live Watermark Preview (Page 1)</p>
            <div className="relative mx-auto flex h-80 w-60 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
              {previewImg && <img src={previewImg} alt="Preview" className="max-h-full max-w-full object-contain" />}
              <div
                style={{
                  opacity,
                  transform: `rotate(${-rotation}deg)`,
                  color,
                  fontSize: `${Math.max(12, Math.min(fontSize * 0.45, 28))}px`,
                }}
                className={`pointer-events-none absolute font-bold ${
                  position === "top-left"
                    ? "left-4 top-6"
                    : position === "top-right"
                    ? "right-4 top-6"
                    : position === "bottom-left"
                    ? "bottom-6 left-4"
                    : position === "bottom-right"
                    ? "bottom-6 right-4"
                    : "inset-0 flex items-center justify-center"
                }`}
              >
                {wmType === "text" ? text : wmImage ? <img src={wmImage} alt="Watermark" className="max-h-16 max-w-24 object-contain" /> : "IMAGE"}
              </div>
            </div>
          </div>
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Watermark Settings</h3>
          <div className="grid grid-cols-2 gap-1 rounded-xl bg-slate-100 p-1 text-xs font-semibold dark:bg-slate-800">
            <button type="button" onClick={() => setWmType("text")} className={`rounded-lg py-1.5 ${wmType === "text" ? "bg-white text-blue-600 shadow-sm dark:bg-slate-900" : "text-slate-500"}`}>Text</button>
            <button type="button" onClick={() => setWmType("image")} className={`rounded-lg py-1.5 ${wmType === "image" ? "bg-white text-blue-600 shadow-sm dark:bg-slate-900" : "text-slate-500"}`}>Image</button>
          </div>

          {wmType === "text" ? (
            <>
              <label className="block text-xs font-medium">
                Watermark Text
                <input value={text} onChange={(e) => setText(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800" />
              </label>
              <div className="grid grid-cols-2 gap-2">
                <label className="block text-xs font-medium">
                  Font Size
                  <input type="number" min={12} max={96} value={fontSize} onChange={(e) => setFontSize(Number(e.target.value))} className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800" />
                </label>
                <label className="block text-xs font-medium">
                  Color
                  <input type="color" value={color} onChange={(e) => setColor(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-200" />
                </label>
              </div>
            </>
          ) : (
            <div className="space-y-1.5">
              <label className="block text-xs font-medium">
                Watermark Image (PNG / JPG)
                <input type="file" accept="image/png,image/jpeg" onChange={handleImageSelect} className="mt-1 block w-full text-xs" />
              </label>
              {!wmImage && (
                <p className="text-[11px] font-medium text-amber-700 dark:text-amber-300">
                  Upload a PNG or JPG image to enable the Add Watermark button.
                </p>
              )}
            </div>
          )}

          <label className="block text-xs font-medium">
            Position
            <select value={position} onChange={(e) => setPosition(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800">
              <option value="center">Center</option>
              <option value="top-left">Top Left</option>
              <option value="top-right">Top Right</option>
              <option value="bottom-left">Bottom Left</option>
              <option value="bottom-right">Bottom Right</option>
            </select>
          </label>

          <label className="block text-xs font-medium">
            Rotation ({rotation}°)
            <input type="range" min={0} max={90} step={15} value={rotation} onChange={(e) => setRotation(Number(e.target.value))} className="mt-1 w-full" />
          </label>

          <label className="block text-xs font-medium">
            Opacity ({Math.round(opacity * 100)}%)
            <input type="range" min={0.1} max={1} step={0.05} value={opacity} onChange={(e) => setOpacity(Number(e.target.value))} className="mt-1 w-full" />
          </label>

          <label className="block text-xs font-medium">
            Page Range (optional)
            <input value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="All pages (or e.g. 1-3)" className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800" />
          </label>

          <button
            type="button"
            disabled={!canApply}
            onClick={handleApply}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Stamp className="h-4 w-4" /> Add Watermark
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading PDF", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Applying watermark across pages", state: backendPct && backendPct >= 50 ? "active" : "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={backendPct}
              currentOperation="Watermarking PDF…"
            />
          )}
          {phase === "result" && job?.download_url && (
            <ResultPanel
              originalFilename={file?.name}
              originalSizeBytes={job.original_bytes}
              outputFilename={job.result_names?.[0] || "watermarked.pdf"}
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
                onChain(nextTool, await fetchResultAsFile(job.download_url, job.result_names?.[0] || "watermarked.pdf"));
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
