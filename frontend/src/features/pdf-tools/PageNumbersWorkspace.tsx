import React, { useEffect, useState } from "react";
import { Hash } from "lucide-react";
import { PageThumbnail } from "../../components/pdf/PageThumbnail";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { OutputPreviewPanel, type PreviewTarget } from "../../components/workflow/OutputPreviewPanel";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { fetchResultAsFile, inspectFile, runPdfJob, type PdfJobStatus } from "../../services/pdfApi";

interface Props {
  initialFile?: File | null;
  onBack: () => void;
  onChain?: (toolId: string, file: File) => void;
}

const POSITIONS = [
  { id: "top-left", label: "Top Left" },
  { id: "top-center", label: "Top Center" },
  { id: "top-right", label: "Top Right" },
  { id: "bottom-left", label: "Bottom Left" },
  { id: "bottom-center", label: "Bottom Center" },
  { id: "bottom-right", label: "Bottom Right" },
];

export const PageNumbersWorkspace: React.FC<Props> = ({ initialFile, onBack, onChain }) => {
  const [file, setFile] = useState<File | null>(initialFile || null);
  const [thumbs, setThumbs] = useState<string[]>([]);
  const [pageCount, setPageCount] = useState(0);
  const [previewIdx, setPreviewIdx] = useState(0);
  const [resultPreview, setResultPreview] = useState<PreviewTarget | null>(null);

  const [position, setPosition] = useState("bottom-center");
  const [startNumber, setStartNumber] = useState("1");
  const [startPage, setStartPage] = useState("1");
  const [endPage, setEndPage] = useState<string>("");
  const [skipFirst, setSkipFirst] = useState(false);
  const [ranges, setRanges] = useState("");
  const [numberFormat, setNumberFormat] = useState("1");
  const [fontFamily, setFontFamily] = useState("helv");
  const [fontSize, setFontSize] = useState(11);
  const [fontColor, setFontColor] = useState("#374151");
  const [opacity, setOpacity] = useState(1.0);
  const [marginX, setMarginX] = useState(36);
  const [marginY, setMarginY] = useState(24);

  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [backendPct, setBackendPct] = useState<number | null>(null);
  const [job, setJob] = useState<PdfJobStatus | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!file) return;
    inspectFile(file, 84)
      .then((info) => {
        if (info.encrypted) {
          setError("This PDF is password-protected. Unlock it first.");
          setPhase("error");
          return;
        }
        setPageCount(info.page_count || 0);
        setThumbs(info.thumbnails || []);
        setEndPage(String(info.page_count || ""));
      })
      .catch((err) => {
        setError(err?.message || "Could not read PDF");
        setPhase("error");
      });
  }, [file]);

  const parsedStartNum = Math.max(1, parseInt(startNumber, 10) || 1);
  const parsedFromPage = parseInt(startPage, 10) || 1;
  const parsedToPage = endPage.trim() ? parseInt(endPage, 10) : pageCount;
  const rangeError =
    !ranges.trim() && pageCount > 0
      ? parsedFromPage < 1 || parsedFromPage > pageCount
        ? `From Page must be between 1 and ${pageCount}.`
        : !parsedToPage || parsedToPage < parsedFromPage || parsedToPage > pageCount
        ? `To Page must be between ${parsedFromPage} and ${pageCount}.`
        : ""
      : "";

  const previewLabel = () => {
    const num = parsedStartNum + previewIdx;
    if (numberFormat === "01") return String(num).padStart(2, "0");
    if (numberFormat === "page_x") return `Page ${num}`;
    if (numberFormat === "page_x_of_y") return `Page ${num} of ${pageCount || 10}`;
    return String(num);
  };

  const handleApply = async () => {
    if (!file) return;
    if (rangeError) {
      setError(rangeError);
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
      form.append("start_number", String(parsedStartNum));
      form.append("number_position", position);
      form.append("number_format", numberFormat);
      form.append("start_page", String(parsedFromPage));
      if (endPage.trim()) form.append("end_page", String(parsedToPage));
      form.append("skip_first", String(skipFirst));
      if (ranges.trim()) form.append("ranges", ranges.trim());
      form.append("font_family", fontFamily);
      form.append("font_size", String(fontSize));
      form.append("font_color", fontColor);
      form.append("opacity", String(opacity));
      form.append("margin_x", String(marginX));
      form.append("margin_y", String(marginY));

      const done = await runPdfJob("page-numbers", form, {
        onUploadProgress: setUploadPct,
        onBackendProgress: setBackendPct,
      });
      setJob(done);
      setPhase("result");
    } catch (err: any) {
      setError(err?.message || "Could not add page numbers");
      setPhase("error");
    }
  };

  return (
    <ToolWorkspaceShell
      sectionLabel="FMS Tools"
      toolTitle="Page Numbers"
      toolDescription="Add customizable page numbers with 6-position placement, custom formats, and live preview."
      onBackToHome={onBack}
      centerContent={
        !file ? (
          <FileUploadZone
            accept="application/pdf"
            formatsLabel="PDF"
            title="Select a PDF to add page numbers"
            onFilesSelected={(f) => {
              setFile(f[0]);
              setPhase("configure");
            }}
          />
        ) : (
          <div className="space-y-4">
            {/* Live Preview */}
            <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="mb-2 flex items-center justify-between text-xs font-semibold text-slate-500">
                <span>Live Preview (Page {previewIdx + 1})</span>
                <span>{pageCount} pages total</span>
              </div>
              <div className="relative mx-auto flex h-80 w-60 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                {thumbs[previewIdx] && (
                  <img src={thumbs[previewIdx]} alt="Preview" className="max-h-full max-w-full object-contain" />
                )}
                {!(skipFirst && previewIdx === 0) && (
                  <span
                    style={{
                      color: fontColor,
                      opacity,
                      fontSize: `${Math.max(9, Math.min(fontSize, 18))}px`,
                    }}
                    className={`absolute font-semibold ${
                      position.startsWith("top") ? "top-3" : "bottom-3"
                    } ${
                      position.endsWith("left")
                        ? "left-4"
                        : position.endsWith("right")
                        ? "right-4"
                        : "left-1/2 -translate-x-1/2"
                    }`}
                  >
                    {previewLabel()}
                  </span>
                )}
              </div>
            </div>

            {/* Thumbnail Strip */}
            <div className="grid grid-cols-3 gap-2.5 sm:grid-cols-4">
              {thumbs.slice(0, 12).map((src, i) => (
                <PageThumbnail
                  key={i}
                  compact
                  pageNumber={i + 1}
                  src={src}
                  selected={i === previewIdx}
                  onSelect={() => setPreviewIdx(i)}
                />
              ))}
            </div>
          </div>
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">Page Number Settings</h3>

          {/* 6-Position Grid */}
          <div>
            <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">Position</span>
            <div className="mt-1.5 grid grid-cols-3 gap-1.5 rounded-xl border border-slate-200 p-2 dark:border-slate-700">
              {POSITIONS.map((pos) => (
                <button
                  key={pos.id}
                  type="button"
                  onClick={() => setPosition(pos.id)}
                  className={`rounded-lg py-2 text-[11px] font-semibold transition ${
                    position === pos.id
                      ? "bg-blue-600 text-white"
                      : "bg-slate-50 text-slate-600 hover:bg-slate-100 dark:bg-slate-800 dark:text-slate-300"
                  }`}
                >
                  {pos.label}
                </button>
              ))}
            </div>
          </div>

          <label className="block text-xs font-medium">
            Number Format
            <select value={numberFormat} onChange={(e) => setNumberFormat(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800">
              <option value="1">1, 2, 3</option>
              <option value="01">01, 02, 03</option>
              <option value="page_x">Page 1</option>
              <option value="page_x_of_y">Page 1 of {pageCount || 10}</option>
            </select>
          </label>

          <div className="grid grid-cols-3 gap-2">
            <label className="block text-xs font-medium">
              Start #
              <input type="number" min={1} value={startNumber} onChange={(e) => setStartNumber(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800" />
            </label>
            <label className="block text-xs font-medium">
              From Page
              <input type="number" min={1} max={pageCount || undefined} value={startPage} onChange={(e) => setStartPage(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800" />
            </label>
            <label className="block text-xs font-medium">
              To Page
              <input type="number" min={1} max={pageCount || undefined} value={endPage} onChange={(e) => setEndPage(e.target.value)} placeholder={pageCount ? String(pageCount) : ""} className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800" />
            </label>
          </div>
          {rangeError && (
            <p className="rounded-lg bg-red-50 px-2.5 py-1.5 text-[11px] font-medium text-red-700 dark:bg-red-950/50 dark:text-red-300">
              {rangeError}
            </p>
          )}

          <label className="flex items-center gap-2 text-xs font-medium">
            <input type="checkbox" checked={skipFirst} onChange={(e) => setSkipFirst(e.target.checked)} />
            Skip first page (cover page)
          </label>

          <label className="block text-xs font-medium">
            Custom Page Range (optional)
            <input value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="e.g. 2-5, 8" className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800" />
          </label>

          <div className="grid grid-cols-3 gap-2">
            <label className="block text-xs font-medium">
              Font
              <select value={fontFamily} onChange={(e) => setFontFamily(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800">
                <option value="helv">Helvetica</option>
                <option value="times">Times</option>
                <option value="cour">Courier</option>
              </select>
            </label>
            <label className="block text-xs font-medium">
              Size
              <input type="number" min={6} max={36} value={fontSize} onChange={(e) => setFontSize(Number(e.target.value) || 10)} className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800" />
            </label>
            <label className="block text-xs font-medium">
              Color
              <input type="color" value={fontColor} onChange={(e) => setFontColor(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-200" />
            </label>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <label className="block text-xs font-medium">
              Margin X ({marginX}pt)
              <input type="number" min={8} max={120} value={marginX} onChange={(e) => setMarginX(Number(e.target.value))} className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800" />
            </label>
            <label className="block text-xs font-medium">
              Margin Y ({marginY}pt)
              <input type="number" min={8} max={120} value={marginY} onChange={(e) => setMarginY(Number(e.target.value))} className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800" />
            </label>
          </div>

          <label className="block text-xs font-medium">
            Opacity ({Math.round(opacity * 100)}%)
            <input type="range" min={0.2} max={1} step={0.1} value={opacity} onChange={(e) => setOpacity(Number(e.target.value))} className="mt-1 w-full" />
          </label>

          <button
            type="button"
            disabled={!file || phase === "processing" || Boolean(rangeError)}
            onClick={handleApply}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Hash className="h-4 w-4" /> ADD PAGE NUMBERS
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading PDF", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Stamping formatted page numbers", state: backendPct && backendPct >= 50 ? "active" : "pending" },
                { id: "3", label: "Validating output PDF", state: "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={backendPct}
              currentOperation="Adding page numbers…"
            />
          )}
          {phase === "result" && job?.download_url && (
            <ResultPanel
              originalFilename={file?.name}
              originalSizeBytes={job.original_bytes}
              outputFilename={job.result_names?.[0] || "numbered.pdf"}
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
              chainOptions={[
                { toolId: "compress", label: "Compress PDF" },
                { toolId: "protect", label: "Protect PDF" },
              ]}
              onChainToTool={async (nextTool) => {
                if (!onChain || !job.download_url) return;
                onChain(nextTool, await fetchResultAsFile(job.download_url, job.result_names?.[0] || "numbered.pdf"));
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
