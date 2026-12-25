import React, { useEffect, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Bold,
  Circle,
  Columns2,
  Copy,
  Eye,
  FilePlus,
  Hand,
  Highlighter,
  ImagePlus,
  Italic,
  Minus,
  MousePointer,
  Pen,
  Redo2,
  RotateCw,
  Square,
  Strikethrough,
  Trash2,
  Type,
  Underline,
  Undo2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { ProcessingTimeline } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel, type ChainOption } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import {
  fetchResultAsFile,
  inspectFile,
  previewEditPage,
  renderPdfPage,
  runPdfJob,
  type EditPreviewResult,
  type PdfJobStatus,
} from "../../services/pdfApi";

type EditorTool =
  | "select"
  | "pan"
  | "text"
  | "image"
  | "rectangle"
  | "circle"
  | "line"
  | "freehand"
  | "highlight"
  | "underline"
  | "strikeout";

interface EditorItem {
  id: string;
  type: Exclude<EditorTool, "select" | "pan">;
  page: number; // 1-based current view page index
  x: number; // PDF points
  y: number;
  x2?: number;
  y2?: number;
  value?: string;
  font_family?: "helv" | "times" | "cour";
  font_size?: number;
  bold?: boolean;
  italic?: boolean;
  color?: string;
  fill_color?: string;
  width?: number;
  opacity?: number;
  points?: Array<[number, number]>;
  data?: string;
}

interface PageEntry {
  sourcePage: number; // 1-based original page or 0 for blank
  rotation: number;
  thumb?: string;
}

interface Props {
  initialFile?: File | null;
  onBack: () => void;
  onChain?: (toolId: string, file: File) => void;
}

export const PdfEditorWorkspace: React.FC<Props> = ({ initialFile, onBack, onChain }) => {
  const [file, setFile] = useState<File | null>(initialFile || null);
  const [pages, setPages] = useState<PageEntry[]>([]);
  const [activeIdx, setActiveIdx] = useState(0);
  const [pageRender, setPageRender] = useState<{ width: number; height: number; image: string } | null>(null);
  const [zoom, setZoom] = useState(1.0);
  const [tool, setTool] = useState<EditorTool>("select");

  const [items, setItems] = useState<EditorItem[]>([]);
  const [history, setHistory] = useState<EditorItem[][]>([[]]);
  const [histIdx, setHistIdx] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);

  // Drawing state
  const [drawingPts, setDrawingPts] = useState<Array<[number, number]>>([]);
  const [dragStart, setDragStart] = useState<[number, number] | null>(null);
  const [dragCurrent, setDragCurrent] = useState<[number, number] | null>(null);
  const [movingOffset, setMovingOffset] = useState<{ id: string; dx: number; dy: number } | null>(null);
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const imgInputRef = useRef<HTMLInputElement | null>(null);

  // Preview state (before & after applying changes)
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewMode, setPreviewMode] = useState<"split" | "edited" | "original">("split");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [livePreview, setLivePreview] = useState<EditPreviewResult | null>(null);
  const [resultPreviewMode, setResultPreviewMode] = useState<"compare" | "pdf" | null>(null);
  const [resultPreviewUrl, setResultPreviewUrl] = useState<string | null>(null);
  const [resultPageIdx, setResultPageIdx] = useState(0);
  const [resultPageCompare, setResultPageCompare] = useState<EditPreviewResult | null>(null);

  // Job state
  const [phase, setPhase] = useState<"edit" | "processing" | "result" | "error">("edit");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [backendPct, setBackendPct] = useState<number | null>(null);
  const [job, setJob] = useState<PdfJobStatus | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!file) return;
    let alive = true;
    inspectFile(file, 72)
      .then((info) => {
        if (!alive) return;
        if (info.encrypted) {
          setError("This PDF is password-protected. Please unlock it first using Unlock PDF.");
          setPhase("error");
          return;
        }
        const entries: PageEntry[] = Array.from({ length: info.page_count || 0 }, (_, i) => ({
          sourcePage: i + 1,
          rotation: 0,
          thumb: info.thumbnails?.[i],
        }));
        setPages(entries);
        setActiveIdx(0);
      })
      .catch((err) => {
        if (alive) {
          setError(err?.message || "Could not read PDF");
          setPhase("error");
        }
      });
    return () => {
      alive = false;
    };
  }, [file]);

  useEffect(() => {
    if (!file || !pages[activeIdx]) return;
    const entry = pages[activeIdx];
    if (entry.sourcePage === 0) {
      const isSwapped = entry.rotation % 180 !== 0;
      setPageRender({ width: isSwapped ? 842 : 595, height: isSwapped ? 595 : 842, image: "" });
      return;
    }
    let alive = true;
    renderPdfPage(file, entry.sourcePage, 150)
      .then((res) => {
        if (!alive) return;
        const isSwapped = entry.rotation % 180 !== 0;
        setPageRender({
          width: isSwapped ? res.height : res.width,
          height: isSwapped ? res.width : res.height,
          image: res.image,
        });
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [file, activeIdx, pages]);

  const buildRotationsMap = () => {
    const rots: Record<string, number> = {};
    pages.forEach((p, idx) => {
      if (p.rotation) rots[String(idx)] = p.rotation;
    });
    return rots;
  };

  const loadLivePreview = async (targetPage = activeIdx + 1) => {
    if (!file) return;
    setPreviewLoading(true);
    try {
      const res = await previewEditPage(file, items, targetPage, {
        dpi: 150,
        pageOrder: pages.map((p) => p.sourcePage),
        rotations: buildRotationsMap(),
      });
      setLivePreview(res);
    } catch (err: any) {
      setError(err?.message || "Could not render preview");
    } finally {
      setPreviewLoading(false);
    }
  };

  useEffect(() => {
    if (!previewOpen || !file) return;
    loadLivePreview(activeIdx + 1);
  }, [previewOpen, activeIdx, items, pages]);

  const commitItems = (next: EditorItem[]) => {
    const sliced = history.slice(0, histIdx + 1);
    const updated = [...sliced, next];
    setHistory(updated);
    setHistIdx(updated.length - 1);
    setItems(next);
    setDirty(true);
  };

  const undo = () => {
    if (histIdx <= 0) return;
    const ni = histIdx - 1;
    setHistIdx(ni);
    setItems(history[ni]);
    setSelectedId(null);
  };

  const redo = () => {
    if (histIdx >= history.length - 1) return;
    const ni = histIdx + 1;
    setHistIdx(ni);
    setItems(history[ni]);
    setSelectedId(null);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        undo();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
        e.preventDefault();
        redo();
      } else if ((e.key === "Delete" || e.key === "Backspace") && selectedId && document.activeElement?.tagName !== "INPUT" && document.activeElement?.tagName !== "TEXTAREA") {
        commitItems(items.filter((it) => it.id !== selectedId));
        setSelectedId(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const toPdfCoords = (e: React.MouseEvent): [number, number] => {
    if (!canvasRef.current || !pageRender) return [72, 72];
    const rect = canvasRef.current.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * pageRender.width;
    const y = ((e.clientY - rect.top) / rect.height) * pageRender.height;
    return [Math.max(0, Math.round(x)), Math.max(0, Math.round(y))];
  };

  const handleCanvasMouseDown = (e: React.MouseEvent) => {
    if (!pageRender || tool === "pan") return;
    const [x, y] = toPdfCoords(e);
    if (tool === "select") {
      setSelectedId(null);
      return;
    }
    if (tool === "text") {
      const id = `txt_${Date.now()}`;
      const newItem: EditorItem = {
        id,
        type: "text",
        page: activeIdx + 1,
        x,
        y,
        value: "New Text",
        font_family: "helv",
        font_size: 16,
        color: "#1e293b",
        opacity: 1,
      };
      commitItems([...items, newItem]);
      setSelectedId(id);
      setTool("select");
      return;
    }
    if (tool === "image") {
      imgInputRef.current?.click();
      return;
    }
    if (tool === "freehand") {
      setDrawingPts([[x, y]]);
      return;
    }
    setDragStart([x, y]);
    setDragCurrent([x, y]);
  };

  const handleCanvasMouseMove = (e: React.MouseEvent) => {
    if (!pageRender) return;
    const [x, y] = toPdfCoords(e);
    if (tool === "freehand" && drawingPts.length > 0) {
      setDrawingPts((prev) => [...prev, [x, y]]);
    } else if (dragStart) {
      setDragCurrent([x, y]);
    } else if (movingOffset) {
      setItems((prev) =>
        prev.map((it) => {
          if (it.id !== movingOffset.id) return it;
          const nx = Math.max(0, x - movingOffset.dx);
          const ny = Math.max(0, y - movingOffset.dy);
          const dx = nx - it.x;
          const dy = ny - it.y;
          const w = it.x2 !== undefined ? it.x2 - it.x : 0;
          const h = it.y2 !== undefined ? it.y2 - it.y : 0;
          return {
            ...it,
            x: nx,
            y: ny,
            ...(it.x2 !== undefined ? { x2: nx + w, y2: ny + h } : {}),
            ...(it.points ? { points: it.points.map(([px, py]) => [px + dx, py + dy] as [number, number]) } : {}),
          };
        })
      );
    }
  };

  const handleCanvasMouseUp = (e: React.MouseEvent) => {
    if (!pageRender) return;
    const [x, y] = toPdfCoords(e);
    if (movingOffset) {
      commitItems(items);
      setMovingOffset(null);
      return;
    }
    if (tool === "freehand" && drawingPts.length > 1) {
      const id = `fh_${Date.now()}`;
      commitItems([
        ...items,
        { id, type: "freehand", page: activeIdx + 1, x: drawingPts[0][0], y: drawingPts[0][1], points: drawingPts, color: "#dc2626", width: 2, opacity: 1 },
      ]);
      setDrawingPts([]);
      setSelectedId(id);
      return;
    }
    if (dragStart && tool !== "select" && tool !== "pan" && tool !== "text" && tool !== "image") {
      const [sx, sy] = dragStart;
      const x1 = tool === "line" ? sx : Math.min(sx, x);
      const y1 = tool === "line" ? sy : Math.min(sy, y);
      const x2 = tool === "line" ? x : Math.max(sx + 20, x);
      const y2 = tool === "line" ? y : Math.max(sy + 14, y);
      const id = `${tool}_${Date.now()}`;
      commitItems([
        ...items,
        {
          id,
          type: tool,
          page: activeIdx + 1,
          x: x1,
          y: y1,
          x2,
          y2,
          color: tool === "highlight" ? "#fde047" : "#2563eb",
          width: 2,
          opacity: tool === "highlight" ? 0.45 : 1,
        },
      ]);
      setDragStart(null);
      setDragCurrent(null);
      setSelectedId(id);
      setTool("select");
    }
  };

  const handleImageUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const imgFile = e.target.files?.[0];
    if (!imgFile) return;
    const reader = new FileReader();
    reader.onload = () => {
      const id = `img_${Date.now()}`;
      commitItems([
        ...items,
        { id, type: "image", page: activeIdx + 1, x: 72, y: 72, x2: 232, y2: 192, data: String(reader.result), opacity: 1 },
      ]);
      setSelectedId(id);
      setTool("select");
    };
    reader.readAsDataURL(imgFile);
    e.target.value = "";
  };

  const updateSelected = (patch: Partial<EditorItem>) => {
    if (!selectedId) return;
    commitItems(items.map((it) => (it.id === selectedId ? { ...it, ...patch } : it)));
  };

  const handleApply = async () => {
    if (!file) return;
    setPhase("processing");
    setUploadPct(0);
    setBackendPct(null);
    setError("");
    try {
      const form = new FormData();
      form.append("files", file);
      form.append("actions", JSON.stringify(items));
      form.append("page_order", pages.map((p) => p.sourcePage).join(","));
      const rots: Record<string, number> = {};
      pages.forEach((p, idx) => {
        if (p.rotation) rots[String(idx)] = p.rotation;
      });
      form.append("rotations", JSON.stringify(rots));

      const done = await runPdfJob("edit", form, {
        onUploadProgress: setUploadPct,
        onBackendProgress: setBackendPct,
      });
      setJob(done);
      setDirty(false);
      setPhase("result");
      // Immediately load Before/After comparison preview for the active page
      try {
        const comp = await previewEditPage(file, items, activeIdx + 1, {
          dpi: 150,
          pageOrder: pages.map((p) => p.sourcePage),
          rotations: buildRotationsMap(),
        });
        setResultPageIdx(activeIdx);
        setResultPageCompare(comp);
        setResultPreviewMode("compare");
      } catch {
        setResultPreviewMode(null);
      }
    } catch (err: any) {
      setError(err?.message || "Failed to save edited PDF");
      setPhase("error");
    }
  };

  const selected = items.find((it) => it.id === selectedId) || null;
  const pageItems = items.filter((it) => it.page === activeIdx + 1);

  if (!file) {
    return (
      <ToolWorkspaceShell
        sectionLabel="FMS Tools"
        toolTitle="Edit PDF"
        toolDescription="Add new text, images, shapes, highlights, and organize pages on a live zoomable canvas."
        onBackToHome={onBack}
        centerContent={
          <FileUploadZone
            accept="application/pdf"
            formatsLabel="PDF"
            title="Select a PDF to open in the Editor"
            onFilesSelected={(f) => setFile(f[0])}
          />
        }
      />
    );
  }

  return (
    <div className="mx-auto max-w-[1220px] space-y-4">
      <input ref={imgInputRef} type="file" accept="image/png,image/jpeg" className="hidden" onChange={handleImageUpload} />

      {/* Top Toolbar */}
      <div className="vts-card flex flex-wrap items-center justify-between gap-2 p-2.5 shadow-sm">
        <div className="flex flex-wrap items-center gap-1">
          {[
            { id: "select", icon: MousePointer, label: "Select" },
            { id: "pan", icon: Hand, label: "Pan" },
            { id: "text", icon: Type, label: "Add Text" },
            { id: "image", icon: ImagePlus, label: "Image" },
            { id: "rectangle", icon: Square, label: "Rect" },
            { id: "circle", icon: Circle, label: "Circle" },
            { id: "line", icon: Minus, label: "Line" },
            { id: "freehand", icon: Pen, label: "Draw" },
            { id: "highlight", icon: Highlighter, label: "Highlight" },
            { id: "underline", icon: Underline, label: "Underline" },
            { id: "strikeout", icon: Strikethrough, label: "Strikeout" },
          ].map((btn) => {
            const Icon = btn.icon;
            return (
              <button
                key={btn.id}
                type="button"
                title={btn.label}
                onClick={() => (btn.id === "image" ? imgInputRef.current?.click() : setTool(btn.id as EditorTool))}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                  tool === btn.id
                    ? "bg-[#0463c2] text-white"
                    : "text-[#0d4073] hover:bg-[#d6e5f5]/60 dark:text-slate-300 dark:hover:bg-[#205081]/50"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span className="hidden xl:inline">{btn.label}</span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1 border-l border-slate-200 pl-2 dark:border-slate-700">
          <button type="button" onClick={undo} disabled={histIdx <= 0} title="Undo (Ctrl+Z)" className="rounded-lg p-1.5 hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-slate-800">
            <Undo2 className="h-4 w-4" />
          </button>
          <button type="button" onClick={redo} disabled={histIdx >= history.length - 1} title="Redo (Ctrl+Y)" className="rounded-lg p-1.5 hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-slate-800">
            <Redo2 className="h-4 w-4" />
          </button>
          <button type="button" onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.15).toFixed(2))))} className="rounded-lg p-1.5 hover:bg-slate-100 dark:hover:bg-slate-800">
            <ZoomOut className="h-4 w-4" />
          </button>
          <span className="px-1 text-xs font-semibold">{Math.round(zoom * 100)}%</span>
          <button type="button" onClick={() => setZoom((z) => Math.min(2.0, Number((z + 0.15).toFixed(2))))} className="rounded-lg p-1.5 hover:bg-slate-100 dark:hover:bg-slate-800">
            <ZoomIn className="h-4 w-4" />
          </button>
          <button type="button" onClick={() => setZoom(1.0)} className="rounded-lg px-2 py-1 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800">
            Fit
          </button>
          <button
            type="button"
            onClick={() => setPreviewOpen((v) => !v)}
            className={`ml-1 inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
              previewOpen
                ? "bg-emerald-600 text-white shadow-sm"
                : "border border-slate-200 bg-slate-50 text-slate-700 hover:border-blue-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
            }`}
          >
            <Eye className="h-3.5 w-3.5" />
            <span>{previewOpen ? "Back to Edit" : "Preview Changes"}</span>
          </button>
        </div>
      </div>

      {/* Note about text overlay vs existing text */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-blue-50 px-3.5 py-2 text-xs text-blue-800 dark:bg-blue-950/50 dark:text-blue-200">
        <span>
          <strong>Overlay Mode:</strong> Text & annotations are added over existing PDF content while preserving the original document structure.
        </span>
        <div className="flex items-center gap-3">
          <span>
            <strong>{items.length}</strong> annotation(s) · <strong>{pages.filter((p) => p.rotation !== 0 || p.sourcePage === 0).length}</strong> page change(s)
          </span>
          {dirty && <span className="font-semibold text-amber-700 dark:text-amber-300">Unsaved changes</span>}
        </div>
      </div>

      {/* 3-Column Editor */}
      <div className="grid gap-4 lg:grid-cols-12">
        {/* LEFT: Thumbnails & Page Management */}
        <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-3 lg:col-span-2 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-slate-500">Pages ({pages.length})</span>
            <button
              type="button"
              title="Insert blank page"
              onClick={() => {
                setPages((prev) => [...prev.slice(0, activeIdx + 1), { sourcePage: 0, rotation: 0 }, ...prev.slice(activeIdx + 1)]);
                setDirty(true);
              }}
              className="rounded p-1 text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-950"
            >
              <FilePlus className="h-4 w-4" />
            </button>
          </div>
          <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1">
            {pages.map((p, idx) => (
              <div
                key={idx}
                onClick={() => setActiveIdx(idx)}
                className={`cursor-pointer rounded-xl border p-1.5 transition ${
                  idx === activeIdx ? "border-blue-600 bg-blue-50/50 dark:bg-blue-950/30" : "border-slate-200 dark:border-slate-800"
                }`}
              >
                <div className="flex h-24 items-center justify-center overflow-hidden rounded bg-slate-100 dark:bg-slate-950">
                  {p.thumb ? (
                    <img src={p.thumb} alt={`Page ${idx + 1}`} style={{ transform: `rotate(${p.rotation}deg)` }} className="max-h-full object-contain" />
                  ) : (
                    <span className="text-[10px] text-slate-400">Blank</span>
                  )}
                </div>
                <div className="mt-1 flex items-center justify-between text-[10px]">
                  <span className="font-semibold">#{idx + 1}</span>
                  <div className="flex gap-0.5" onClick={(e) => e.stopPropagation()}>
                    <button type="button" onClick={() => setPages((prev) => prev.map((it, i) => (i === idx ? { ...it, rotation: (it.rotation + 90) % 360 } : it)))} className="p-0.5 hover:text-blue-600"><RotateCw className="h-3 w-3" /></button>
                    <button type="button" onClick={() => setPages((prev) => [...prev.slice(0, idx + 1), { ...prev[idx] }, ...prev.slice(idx + 1)])} className="p-0.5 hover:text-blue-600"><Copy className="h-3 w-3" /></button>
                    {idx > 0 && <button type="button" onClick={() => setPages((prev) => { const n = [...prev]; [n[idx - 1], n[idx]] = [n[idx], n[idx - 1]]; return n; })} className="p-0.5"><ArrowUp className="h-3 w-3" /></button>}
                    {idx < pages.length - 1 && <button type="button" onClick={() => setPages((prev) => { const n = [...prev]; [n[idx + 1], n[idx]] = [n[idx], n[idx + 1]]; return n; })} className="p-0.5"><ArrowDown className="h-3 w-3" /></button>}
                    {pages.length > 1 && <button type="button" onClick={() => { setPages((prev) => prev.filter((_, i) => i !== idx)); setActiveIdx(Math.max(0, idx - 1)); }} className="p-0.5 text-rose-500"><Trash2 className="h-3 w-3" /></button>}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* CENTER: Zoomable Interactive Canvas OR Before/After Live Preview */}
        <div className="flex flex-col items-center overflow-auto rounded-2xl border border-slate-200 bg-slate-100 p-4 lg:col-span-7 dark:border-slate-800 dark:bg-slate-950">
          {previewOpen ? (
            <div className="w-full space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-800 dark:bg-slate-900">
                <div className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-200">
                  <Columns2 className="h-4 w-4 text-emerald-600" />
                  <span>PDF Output Preview (Page {activeIdx + 1} of {pages.length})</span>
                </div>
                <div className="flex flex-wrap items-center gap-1">
                  {(["split", "edited", "original"] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setPreviewMode(m)}
                      className={`rounded-lg px-2.5 py-1 text-xs font-semibold capitalize ${
                        previewMode === m ? "bg-blue-600 text-white" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                      }`}
                    >
                      {m === "split" ? "Before | After" : m}
                    </button>
                  ))}
                </div>
              </div>

              {previewLoading && (
                <div className="rounded-xl bg-white p-6 text-center text-xs text-slate-500 dark:bg-slate-900">
                  Rendering live PDF preview…
                </div>
              )}

              {!previewLoading && livePreview && (
                <div className={`grid gap-3 ${previewMode === "split" ? "md:grid-cols-2" : "grid-cols-1"}`}>
                  {previewMode !== "edited" && (
                    <div className="space-y-1.5 rounded-xl border border-slate-200 bg-white p-2.5 dark:border-slate-800 dark:bg-slate-900">
                      <div className="flex items-center justify-between text-[11px] font-semibold text-slate-500">
                        <span>Before (Original)</span>
                        <span>{livePreview.source_page > 0 ? `Source Page ${livePreview.source_page}` : "Inserted Blank Page"}</span>
                      </div>
                      {livePreview.original_image ? (
                        <img src={livePreview.original_image} alt="Original PDF Page" className="w-full rounded border border-slate-200 bg-white" />
                      ) : (
                        <div className="flex h-64 items-center justify-center rounded border border-dashed border-slate-300 text-xs text-slate-400">
                          New blank page (no original page)
                        </div>
                      )}
                    </div>
                  )}
                  {previewMode !== "original" && (
                    <div className="space-y-1.5 rounded-xl border-2 border-emerald-500/60 bg-white p-2.5 dark:bg-slate-900">
                      <div className="flex items-center justify-between text-[11px] font-semibold text-emerald-700 dark:text-emerald-400">
                        <span>After (Edited PDF)</span>
                        <span>{Math.round(livePreview.width)} × {Math.round(livePreview.height)} pt</span>
                      </div>
                      <img src={livePreview.edited_image} alt="Edited PDF Page" className="w-full rounded border border-slate-200 bg-white" />
                    </div>
                  )}
                </div>
              )}
            </div>
          ) : pageRender && (
            <div
              ref={canvasRef}
              onMouseDown={handleCanvasMouseDown}
              onMouseMove={handleCanvasMouseMove}
              onMouseUp={handleCanvasMouseUp}
              style={{
                width: `${pageRender.width * zoom}px`,
                height: `${pageRender.height * zoom}px`,
                cursor: tool === "select" ? "default" : tool === "pan" ? "grab" : "crosshair",
              }}
              className="relative shrink-0 select-none overflow-hidden bg-white shadow-lg"
            >
              {pageRender.image && (() => {
                const rot = pages[activeIdx]?.rotation || 0;
                const swapped = rot % 180 !== 0;
                return (
                  <img
                    src={pageRender.image}
                    alt="PDF Page"
                    draggable={false}
                    style={
                      rot
                        ? {
                            position: "absolute",
                            left: "50%",
                            top: "50%",
                            width: swapped ? `${pageRender.height * zoom}px` : "100%",
                            height: swapped ? `${pageRender.width * zoom}px` : "100%",
                            transform: `translate(-50%, -50%) rotate(${rot}deg)`,
                          }
                        : undefined
                    }
                    className={rot ? "pointer-events-none object-contain" : "h-full w-full object-contain pointer-events-none"}
                  />
                );
              })()}

              {/* Interactive Overlay */}
              <svg className="absolute inset-0 h-full w-full" viewBox={`0 0 ${pageRender.width} ${pageRender.height}`}>
                {pageItems.map((it) => {
                  const isSel = it.id === selectedId;
                  if (it.type === "rectangle" || it.type === "highlight" || it.type === "underline" || it.type === "strikeout") {
                    const w = (it.x2 || it.x + 80) - it.x;
                    const h = (it.y2 || it.y + 30) - it.y;
                    return (
                      <rect
                        key={it.id}
                        x={it.x}
                        y={it.y}
                        width={w}
                        height={h}
                        fill={it.type === "highlight" ? it.color : it.fill_color || "transparent"}
                        fillOpacity={it.type === "highlight" ? 0.35 : it.opacity ?? 1}
                        stroke={isSel ? "#2563eb" : it.color || "#2563eb"}
                        strokeWidth={isSel ? 3 : it.width || 2}
                        strokeDasharray={isSel ? "4 2" : undefined}
                        onMouseDown={(e) => {
                          e.stopPropagation();
                          setSelectedId(it.id);
                          const [cx, cy] = toPdfCoords(e);
                          setMovingOffset({ id: it.id, dx: cx - it.x, dy: cy - it.y });
                        }}
                      />
                    );
                  }
                  if (it.type === "circle") {
                    const cx = (it.x + (it.x2 || it.x + 60)) / 2;
                    const cy = (it.y + (it.y2 || it.y + 60)) / 2;
                    const rx = Math.abs((it.x2 || it.x + 60) - it.x) / 2;
                    const ry = Math.abs((it.y2 || it.y + 60) - it.y) / 2;
                    return (
                      <ellipse
                        key={it.id}
                        cx={cx}
                        cy={cy}
                        rx={rx}
                        ry={ry}
                        fill={it.fill_color || "transparent"}
                        fillOpacity={it.opacity ?? 1}
                        stroke={isSel ? "#2563eb" : it.color || "#2563eb"}
                        strokeWidth={isSel ? 3 : it.width || 2}
                        strokeDasharray={isSel ? "4 2" : undefined}
                        onMouseDown={(e) => {
                          e.stopPropagation();
                          setSelectedId(it.id);
                          const [px, py] = toPdfCoords(e);
                          setMovingOffset({ id: it.id, dx: px - it.x, dy: py - it.y });
                        }}
                      />
                    );
                  }
                  if (it.type === "line") {
                    return (
                      <line
                        key={it.id}
                        x1={it.x}
                        y1={it.y}
                        x2={it.x2 || it.x + 80}
                        y2={it.y2 || it.y}
                        stroke={isSel ? "#2563eb" : it.color || "#2563eb"}
                        strokeWidth={(it.width || 2) + (isSel ? 1 : 0)}
                        strokeDasharray={isSel ? "4 2" : undefined}
                        onMouseDown={(e) => {
                          e.stopPropagation();
                          setSelectedId(it.id);
                          const [px, py] = toPdfCoords(e);
                          setMovingOffset({ id: it.id, dx: px - it.x, dy: py - it.y });
                        }}
                      />
                    );
                  }
                  if (it.type === "freehand" && it.points?.length) {
                    return (
                      <polyline
                        key={it.id}
                        fill="none"
                        stroke={it.color || "#dc2626"}
                        strokeWidth={it.width || 2}
                        strokeDasharray={isSel ? "4 2" : undefined}
                        points={it.points.map((p) => p.join(",")).join(" ")}
                        onMouseDown={(e) => {
                          e.stopPropagation();
                          setSelectedId(it.id);
                          const [px, py] = toPdfCoords(e);
                          setMovingOffset({ id: it.id, dx: px - it.x, dy: py - it.y });
                        }}
                      />
                    );
                  }
                  if (it.type === "image" && it.data) {
                    return (
                      <image
                        key={it.id}
                        href={it.data}
                        x={it.x}
                        y={it.y}
                        width={(it.x2 || it.x + 120) - it.x}
                        height={(it.y2 || it.y + 90) - it.y}
                        opacity={it.opacity ?? 1}
                        onMouseDown={(e) => {
                          e.stopPropagation();
                          setSelectedId(it.id);
                          const [cx, cy] = toPdfCoords(e);
                          setMovingOffset({ id: it.id, dx: cx - it.x, dy: cy - it.y });
                        }}
                      />
                    );
                  }
                  if (it.type === "text") {
                    return (
                      <text
                        key={it.id}
                        x={it.x}
                        y={it.y}
                        fontSize={it.font_size || 16}
                        fontWeight={it.bold ? "bold" : "normal"}
                        fontStyle={it.italic ? "italic" : "normal"}
                        fill={it.color || "#1e293b"}
                        fillOpacity={it.opacity ?? 1}
                        style={{ cursor: "move" }}
                        onMouseDown={(e) => {
                          e.stopPropagation();
                          setSelectedId(it.id);
                          const [cx, cy] = toPdfCoords(e);
                          setMovingOffset({ id: it.id, dx: cx - it.x, dy: cy - it.y });
                        }}
                      >
                        {it.value}
                      </text>
                    );
                  }
                  return null;
                })}
                {drawingPts.length > 1 && (
                  <polyline fill="none" stroke="#dc2626" strokeWidth={2} points={drawingPts.map((p) => p.join(",")).join(" ")} />
                )}
                {dragStart && dragCurrent && tool !== "select" && tool !== "pan" && tool !== "text" && tool !== "image" && tool !== "freehand" && (() => {
                  const [sx, sy] = dragStart;
                  const [cx, cy] = dragCurrent;
                  if (tool === "line") {
                    return <line x1={sx} y1={sy} x2={cx} y2={cy} stroke="#2563eb" strokeWidth={2} strokeDasharray="4 2" />;
                  }
                  const rx = Math.min(sx, cx);
                  const ry = Math.min(sy, cy);
                  const rw = Math.max(4, Math.abs(cx - sx));
                  const rh = Math.max(4, Math.abs(cy - sy));
                  if (tool === "circle") {
                    return <ellipse cx={rx + rw / 2} cy={ry + rh / 2} rx={rw / 2} ry={rh / 2} fill="rgba(37,99,235,0.08)" stroke="#2563eb" strokeWidth={2} strokeDasharray="4 2" />;
                  }
                  return (
                    <rect
                      x={rx}
                      y={ry}
                      width={rw}
                      height={rh}
                      fill={tool === "highlight" ? "rgba(253,224,71,0.35)" : "rgba(37,99,235,0.08)"}
                      stroke={tool === "highlight" ? "#eab308" : "#2563eb"}
                      strokeWidth={1.5}
                      strokeDasharray="4 2"
                    />
                  );
                })()}
              </svg>
            </div>
          )}
        </div>

        {/* RIGHT: Properties Panel */}
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 lg:col-span-3 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-bold">Properties</h3>
          {!selected ? (
            <p className="text-xs text-slate-500">
              Click any tool on the top toolbar to add text, shapes, highlights, or images, or click an existing object to customize it.
            </p>
          ) : (
            <div className="space-y-3 text-xs">
              {selected.type === "text" && (
                <>
                  <label className="block font-medium">
                    Text Content
                    <input
                      value={selected.value || ""}
                      onChange={(e) => updateSelected({ value: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-800"
                    />
                  </label>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="block font-medium">
                      Font
                      <select
                        value={selected.font_family || "helv"}
                        onChange={(e) => updateSelected({ font_family: e.target.value as any })}
                        className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 dark:border-slate-700 dark:bg-slate-800"
                      >
                        <option value="helv">Helvetica</option>
                        <option value="times">Times</option>
                        <option value="cour">Courier</option>
                      </select>
                    </label>
                    <label className="block font-medium">
                      Size
                      <input
                        type="number"
                        min={8}
                        max={72}
                        value={selected.font_size || 16}
                        onChange={(e) => updateSelected({ font_size: Number(e.target.value) })}
                        className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 dark:border-slate-700 dark:bg-slate-800"
                      />
                    </label>
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => updateSelected({ bold: !selected.bold })}
                      className={`rounded-lg border px-2.5 py-1.5 ${selected.bold ? "bg-blue-600 text-white" : "border-slate-200 dark:border-slate-700"}`}
                    >
                      <Bold className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => updateSelected({ italic: !selected.italic })}
                      className={`rounded-lg border px-2.5 py-1.5 ${selected.italic ? "bg-blue-600 text-white" : "border-slate-200 dark:border-slate-700"}`}
                    >
                      <Italic className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </>
              )}

              <label className="block font-medium">
                Color
                <input
                  type="color"
                  value={selected.color || "#2563eb"}
                  onChange={(e) => updateSelected({ color: e.target.value })}
                  className="mt-1 h-8 w-full cursor-pointer rounded border border-slate-200"
                />
              </label>

              {(selected.type === "rectangle" || selected.type === "circle") && (
                <>
                  <label className="block font-medium">
                    Fill Color (optional)
                    <div className="mt-1 flex items-center gap-2">
                      <input
                        type="color"
                        value={selected.fill_color || "#ffffff"}
                        onChange={(e) => updateSelected({ fill_color: e.target.value })}
                        className="h-8 flex-1 cursor-pointer rounded border border-slate-200"
                      />
                      {selected.fill_color && (
                        <button
                          type="button"
                          onClick={() => updateSelected({ fill_color: undefined })}
                          className="rounded border border-slate-200 px-2 py-1 text-[11px] hover:bg-slate-100 dark:border-slate-700"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                  </label>
                  <label className="block font-medium">
                    Border Thickness ({selected.width || 2}px)
                    <input
                      type="range"
                      min={1}
                      max={10}
                      value={selected.width || 2}
                      onChange={(e) => updateSelected({ width: Number(e.target.value) })}
                      className="mt-1 w-full"
                    />
                  </label>
                </>
              )}

              <label className="block font-medium">
                Opacity ({Math.round((selected.opacity ?? 1) * 100)}%)
                <input
                  type="range"
                  min={0.1}
                  max={1}
                  step={0.05}
                  value={selected.opacity ?? 1}
                  onChange={(e) => updateSelected({ opacity: Number(e.target.value) })}
                  className="mt-1 w-full"
                />
              </label>

              <button
                type="button"
                onClick={() => {
                  commitItems(items.filter((it) => it.id !== selected.id));
                  setSelectedId(null);
                }}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-rose-50 px-3 py-2 font-semibold text-rose-600 hover:bg-rose-100 dark:bg-rose-950/50 dark:text-rose-300"
              >
                <Trash2 className="h-3.5 w-3.5" /> Delete Object
              </button>
            </div>
          )}

          <div className="space-y-2 border-t border-slate-200 pt-4 dark:border-slate-800">
            <button
              type="button"
              onClick={() => setPreviewOpen((v) => !v)}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-700 hover:border-blue-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
            >
              <Eye className="h-3.5 w-3.5" />
              {previewOpen ? "Return to Editor Canvas" : "Preview Before / After"}
            </button>
            <button
              type="button"
              disabled={phase === "processing"}
              onClick={handleApply}
              className="w-full rounded-xl bg-[#0463c2] px-4 py-3 text-sm font-semibold text-white shadow-sm hover:bg-[#0d4073] disabled:opacity-50"
            >
              {phase === "processing" ? "Saving PDF…" : "Apply Changes"}
            </button>
          </div>
        </div>
      </div>

      {/* Bottom Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300">
        <span>Page {activeIdx + 1} of {pages.length}</span>
        <span>Zoom: {Math.round(zoom * 100)}%</span>
        <button type="button" onClick={onBack} className="font-semibold text-blue-600 hover:underline">Back to Tools</button>
      </div>

      {phase === "processing" && (
        <ProcessingTimeline
          stages={[
            { id: "1", label: "Uploading PDF & edits", state: uploadPct === 100 ? "completed" : "active" },
            { id: "2", label: "Applying annotations & page structure", state: backendPct && backendPct >= 50 ? "active" : "pending" },
            { id: "3", label: "Preparing edited PDF", state: "pending" },
          ]}
          uploadProgress={uploadPct}
          backendProgress={backendPct}
          currentOperation="Writing edited PDF…"
        />
      )}

      {phase === "result" && job?.download_url && (
        <ResultPanel
          title="Your edited PDF is ready."
          originalFilename={file.name}
          originalSizeBytes={job.original_bytes}
          outputFilename={job.result_names?.[0] || "edited.pdf"}
          processedSizeBytes={job.result_bytes}
          downloadHref={job.download_url}
          onPreview={async () => {
            if (resultPreviewMode === "pdf") {
              setResultPreviewMode("compare");
              return;
            }
            if (!resultPreviewUrl) {
              try {
                const res = await fetch(job.download_url!);
                if (!res.ok) throw new Error("Could not load edited PDF preview.");
                const blob = await res.blob();
                setResultPreviewUrl(URL.createObjectURL(blob));
              } catch (err: any) {
                setError(err?.message || "Could not load edited PDF preview.");
                return;
              }
            }
            setResultPreviewMode("pdf");
          }}
          chainOptions={[
            { toolId: "compress", label: "Compress PDF" },
            { toolId: "protect", label: "Protect PDF" },
          ]}
          onChainToTool={async (nextTool) => {
            if (!onChain || !job.download_url) return;
            const nextFile = await fetchResultAsFile(job.download_url, job.result_names?.[0] || "edited.pdf");
            onChain(nextTool, nextFile);
          }}
          onProcessAnother={() => {
            if (resultPreviewUrl) URL.revokeObjectURL(resultPreviewUrl);
            setResultPreviewUrl(null);
            setResultPageCompare(null);
            setResultPreviewMode(null);
            setFile(null);
            setItems([]);
            setPhase("edit");
          }}
          onBackToTools={onBack}
        >
          {resultPreviewMode === "compare" && resultPageCompare && (
            <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-950">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-slate-700 dark:text-slate-200">
                  Changes Preview — Page {resultPageIdx + 1} of {resultPageCompare.page_count}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={resultPageIdx <= 0}
                    onClick={async () => {
                      const nextIdx = resultPageIdx - 1;
                      setResultPageIdx(nextIdx);
                      const comp = await previewEditPage(file, items, nextIdx + 1, {
                        dpi: 150,
                        pageOrder: pages.map((p) => p.sourcePage),
                        rotations: buildRotationsMap(),
                      });
                      setResultPageCompare(comp);
                    }}
                    className="rounded border border-slate-200 bg-white px-2 py-1 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900"
                  >
                    Prev
                  </button>
                  <button
                    type="button"
                    disabled={resultPageIdx >= resultPageCompare.page_count - 1}
                    onClick={async () => {
                      const nextIdx = resultPageIdx + 1;
                      setResultPageIdx(nextIdx);
                      const comp = await previewEditPage(file, items, nextIdx + 1, {
                        dpi: 150,
                        pageOrder: pages.map((p) => p.sourcePage),
                        rotations: buildRotationsMap(),
                      });
                      setResultPageCompare(comp);
                    }}
                    className="rounded border border-slate-200 bg-white px-2 py-1 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900"
                  >
                    Next
                  </button>
                </div>
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1 rounded-lg border border-slate-200 bg-white p-2 dark:border-slate-800 dark:bg-slate-900">
                  <span className="text-[11px] font-semibold text-slate-500">Before (Original)</span>
                  {resultPageCompare.original_image ? (
                    <img src={resultPageCompare.original_image} alt="Before" className="w-full rounded border border-slate-200" />
                  ) : (
                    <div className="flex h-48 items-center justify-center text-xs text-slate-400">Inserted blank page</div>
                  )}
                </div>
                <div className="space-y-1 rounded-lg border-2 border-emerald-500/60 bg-white p-2 dark:bg-slate-900">
                  <span className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-400">After (Edited PDF)</span>
                  <img src={resultPageCompare.edited_image} alt="After" className="w-full rounded border border-slate-200" />
                </div>
              </div>
            </div>
          )}
          {resultPreviewMode === "pdf" && resultPreviewUrl && (
            <iframe src={resultPreviewUrl} title="Edited PDF Preview" className="h-[520px] w-full rounded-xl border border-slate-200" />
          )}
        </ResultPanel>
      )}

      {phase === "error" && <ErrorPanel message={error} onRetry={handleApply} onBack={onBack} />}
    </div>
  );
};
