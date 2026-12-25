import React, { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, FilePlus, Layers, RotateCw, Scissors } from "lucide-react";
import { PageThumbnail } from "../../components/pdf/PageThumbnail";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { OutputPreviewPanel, type PreviewTarget } from "../../components/workflow/OutputPreviewPanel";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import { fetchResultAsFile, inspectFile, runPdfJob, type PdfJobStatus } from "../../services/pdfApi";

interface Props {
  mode: "split" | "organize" | "rotate";
  initialFile?: File | null;
  onBack: () => void;
  onChain?: (toolId: string, file: File) => void;
}

interface OrgPage {
  sourcePage: number; // 0 for blank
  rotation: number;
  thumb?: string;
}

export const VisualPagesWorkspace: React.FC<Props> = ({ mode, initialFile, onBack, onChain }) => {
  const [file, setFile] = useState<File | null>(initialFile || null);
  const [pages, setPages] = useState<OrgPage[]>([]);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [resultPreview, setResultPreview] = useState<PreviewTarget | null>(null);

  // Split options
  const [splitType, setSplitType] = useState<"selected" | "ranges" | "every">("selected");
  const [ranges, setRanges] = useState("");
  const [mergeSelected, setMergeSelected] = useState(true);

  // Rotate options
  const [rotateDegrees, setRotateDegrees] = useState(90);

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
        const entries: OrgPage[] = Array.from({ length: info.page_count || 0 }, (_, i) => ({
          sourcePage: i + 1,
          rotation: 0,
          thumb: info.thumbnails?.[i],
        }));
        setPages(entries);
        setSelected(new Set());
      })
      .catch((err) => {
        setError(err?.message || "Could not read PDF");
        setPhase("error");
      });
  }, [file]);

  const toggleSelect = (idx: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const handleRun = async () => {
    if (!file) return;
    setPhase("processing");
    setUploadPct(0);
    setBackendPct(null);
    setError("");
    try {
      const form = new FormData();
      form.append("files", file);

      if (mode === "split") {
        if (splitType === "every") {
          form.append("every_page", "true");
        } else if (splitType === "selected") {
          const picked = Array.from(selected).map((i) => i + 1).sort((a, b) => a - b);
          if (!picked.length) throw new Error("Select at least one page thumbnail to split/extract.");
          form.append("ranges", picked.join(","));
          form.append("merge_ranges", String(mergeSelected));
        } else {
          if (!ranges.trim()) throw new Error("Enter page ranges (e.g. 1-3, 5).");
          form.append("ranges", ranges.trim());
          form.append("merge_ranges", String(mergeSelected));
        }
      } else if (mode === "organize") {
        form.append("page_order", pages.map((p) => p.sourcePage).join(","));
        const rots: Record<string, number> = {};
        pages.forEach((p, i) => {
          if (p.rotation) rots[String(i)] = p.rotation;
        });
        if (Object.keys(rots).length) form.append("rotations", JSON.stringify(rots));
      } else if (mode === "rotate") {
        const perPage: Record<string, number> = {};
        pages.forEach((p, i) => {
          if (p.rotation) perPage[String(i + 1)] = p.rotation;
        });
        if (Object.keys(perPage).length) {
          form.append("per_page_rotations", JSON.stringify(perPage));
        } else {
          form.append("degrees", String(rotateDegrees));
          if (selected.size > 0) {
            form.append("page_numbers", Array.from(selected).map((i) => i + 1).join(","));
          }
        }
      }

      const done = await runPdfJob(mode, form, {
        onUploadProgress: setUploadPct,
        onBackendProgress: setBackendPct,
      });
      setJob(done);
      setPhase("result");
    } catch (err: any) {
      setError(err?.message || "Operation failed");
      setPhase("error");
    }
  };

  const titles = {
    split: { title: "Split PDF", desc: "Select pages visually, split by ranges, or extract every page.", btn: "Split PDF", icon: Scissors },
    organize: { title: "Organize PDF", desc: "Reorder, rotate, duplicate, delete, or insert blank pages.", btn: "Save Organized PDF", icon: Layers },
    rotate: { title: "Rotate PDF", desc: "Rotate individual pages, selected pages, or all pages.", btn: "Apply Rotation", icon: RotateCw },
  }[mode];
  const Icon = titles.icon;

  return (
    <ToolWorkspaceShell
      sectionLabel="FMS Tools"
      toolTitle={titles.title}
      toolDescription={titles.desc}
      onBackToHome={onBack}
      centerContent={
        !file ? (
          <FileUploadZone
            accept="application/pdf"
            formatsLabel="PDF"
            title={`Select a PDF for ${titles.title}`}
            onFilesSelected={(f) => {
              setFile(f[0]);
              setPhase("configure");
            }}
          />
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
              <span>{pages.length} pages · {selected.size} selected</span>
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={() => setSelected(new Set(pages.map((_, i) => i)))} className="font-semibold text-blue-600 hover:underline">Select All</button>
                <button type="button" onClick={() => setSelected(new Set())} className="font-semibold text-slate-500 hover:underline">Clear Selection</button>
                {mode === "organize" && (
                  <button
                    type="button"
                    onClick={() => setPages((p) => [...p, { sourcePage: 0, rotation: 0 }])}
                    className="inline-flex items-center gap-1 rounded-lg bg-blue-50 px-2 py-0.5 font-semibold text-blue-700"
                  >
                    <FilePlus className="h-3.5 w-3.5" /> Add Blank Page
                  </button>
                )}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
              {pages.map((p, idx) => (
                <div key={idx} className="space-y-1">
                  <PageThumbnail
                    pageNumber={p.sourcePage}
                    src={p.thumb}
                    rotation={p.rotation}
                    selected={selected.has(idx)}
                    onSelect={() => toggleSelect(idx)}
                    onRotate={
                      mode !== "split"
                        ? () => setPages((prev) => prev.map((it, i) => (i === idx ? { ...it, rotation: (it.rotation + 90) % 360 } : it)))
                        : undefined
                    }
                    onDuplicate={
                      mode === "organize"
                        ? () => setPages((prev) => [...prev.slice(0, idx + 1), { ...prev[idx] }, ...prev.slice(idx + 1)])
                        : undefined
                    }
                    onDelete={
                      mode === "organize" && pages.length > 1
                        ? () => setPages((prev) => prev.filter((_, i) => i !== idx))
                        : undefined
                    }
                  />
                  {mode === "organize" && pages.length > 1 && (
                    <div className="flex justify-center gap-2">
                      <button
                        type="button"
                        disabled={idx === 0}
                        onClick={() => setPages((prev) => { const n = [...prev]; [n[idx - 1], n[idx]] = [n[idx], n[idx - 1]]; return n; })}
                        className="rounded border border-slate-200 px-1.5 py-0.5 text-[10px] disabled:opacity-30 dark:border-slate-700"
                      >
                        <ArrowLeft className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        disabled={idx === pages.length - 1}
                        onClick={() => setPages((prev) => { const n = [...prev]; [n[idx + 1], n[idx]] = [n[idx], n[idx + 1]]; return n; })}
                        className="rounded border border-slate-200 px-1.5 py-0.5 text-[10px] disabled:opacity-30 dark:border-slate-700"
                      >
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )
      }
      rightPanel={
        <div className="space-y-4">
          <h3 className="text-sm font-bold">{titles.title} Settings</h3>

          {mode === "split" && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-3 gap-1 rounded-xl bg-slate-100 p-1 font-semibold dark:bg-slate-800">
                <button type="button" onClick={() => setSplitType("selected")} className={`rounded-lg py-1.5 ${splitType === "selected" ? "bg-white text-blue-600 shadow-sm dark:bg-slate-900" : "text-slate-500"}`}>Selected</button>
                <button type="button" onClick={() => setSplitType("ranges")} className={`rounded-lg py-1.5 ${splitType === "ranges" ? "bg-white text-blue-600 shadow-sm dark:bg-slate-900" : "text-slate-500"}`}>Ranges</button>
                <button type="button" onClick={() => setSplitType("every")} className={`rounded-lg py-1.5 ${splitType === "every" ? "bg-white text-blue-600 shadow-sm dark:bg-slate-900" : "text-slate-500"}`}>All Pages</button>
              </div>
              {splitType === "ranges" && (
                <label className="block font-medium">
                  Page Ranges
                  <input value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="e.g. 1-3, 5" className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 dark:border-slate-700 dark:bg-slate-800" />
                </label>
              )}
              {splitType !== "every" && (
                <label className="flex items-center gap-2 font-medium">
                  <input type="checkbox" checked={mergeSelected} onChange={(e) => setMergeSelected(e.target.checked)} />
                  Combine extracted pages into one PDF
                </label>
              )}
            </div>
          )}

          {mode === "rotate" && (
            <div className="space-y-3 text-xs">
              <label className="block font-medium">
                Quick Rotate {selected.size > 0 ? "Selected Pages" : "All Pages"}
                <select value={rotateDegrees} onChange={(e) => setRotateDegrees(Number(e.target.value))} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-800">
                  <option value={90}>90° clockwise</option>
                  <option value={180}>180°</option>
                  <option value={270}>90° counter-clockwise</option>
                </select>
              </label>
              <button
                type="button"
                onClick={() =>
                  setPages((prev) =>
                    prev.map((p, idx) =>
                      selected.size === 0 || selected.has(idx)
                        ? { ...p, rotation: (p.rotation + rotateDegrees) % 360 }
                        : p
                    )
                  )
                }
                className="w-full rounded-xl border border-slate-200 py-2 font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                Preview Rotation on Thumbnails
              </button>
            </div>
          )}

          {mode === "organize" && (
            <p className="text-xs text-slate-500">
              Use the arrow, rotate, duplicate, and delete controls on each page thumbnail, or insert a blank page.
            </p>
          )}

          <button
            type="button"
            disabled={!file || phase === "processing"}
            onClick={handleRun}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Icon className="h-4 w-4" /> {titles.btn}
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={[
                { id: "1", label: "Uploading PDF", state: uploadPct === 100 ? "completed" : "active" },
                { id: "2", label: "Processing page structure", state: backendPct && backendPct >= 50 ? "active" : "pending" },
              ]}
              uploadProgress={uploadPct}
              backendProgress={backendPct}
              currentOperation="Updating PDF pages…"
            />
          )}
          {phase === "result" && job?.download_url && (
            <ResultPanel
              originalFilename={file?.name}
              originalSizeBytes={job.original_bytes}
              outputFilename={job.result_names?.[0] || "output.pdf"}
              processedSizeBytes={job.result_bytes}
              downloadHref={job.download_url}
              itemUrls={job.item_urls.map((u, i) => ({ url: u, name: job.result_names[i] || `part-${i + 1}.pdf` }))}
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
              chainOptions={job.result_count === 1 ? [{ toolId: "compress", label: "Compress PDF" }, { toolId: "page-numbers", label: "Page Numbers" }] : undefined}
              onChainToTool={async (nextTool) => {
                if (!onChain || !job.download_url) return;
                onChain(nextTool, await fetchResultAsFile(job.download_url, job.result_names?.[0] || "output.pdf"));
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
          {phase === "error" && <ErrorPanel message={error} onRetry={handleRun} onBack={onBack} />}
        </>
      }
    />
  );
};
