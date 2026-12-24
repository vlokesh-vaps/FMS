import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Clock,
  Combine,
  FileCheck2,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Hash,
  Image as ImageIcon,
  Layers,
  Loader2,
  Lock,
  Minimize2,
  PenTool,
  Presentation,
  RotateCw,
  Scissors,
  Search,
  Stamp,
  Type,
  Unlock,
} from "lucide-react";
import { BatchQueuePanel } from "../../components/workflow/BatchQueuePanel";
import { DocumentPreview } from "../../components/workflow/DocumentPreview";
import { ErrorPanel } from "../../components/workflow/ErrorPanel";
import { FileList } from "../../components/workflow/FileList";
import { FileUploadZone } from "../../components/workflow/FileUploadZone";
import { ProcessingTimeline, type ProcessingStage } from "../../components/workflow/ProcessingTimeline";
import { ResultPanel, type ChainOption } from "../../components/workflow/ResultPanel";
import { ToolWorkspaceShell } from "../../components/workflow/ToolWorkspaceShell";
import {
  cancelBatch,
  createBatch,
  fetchResultAsFile,
  getBatch,
  inspectFile,
  previewBatchItemDocx,
  previewBatchItemStructured,
  previewJobDocx,
  previewJobStructured,
  retryBatch,
  runPdfJob,
  uploadFileChunked,
  type BatchItemStatus,
  type BatchStatus,
  type DocxPreviewResult,
  type PdfInspectResult,
  type PdfJobStatus,
  type PptxPreviewResult,
  type XlsxPreviewResult,
} from "../../services/pdfApi";
import { PageNumbersWorkspace } from "./PageNumbersWorkspace";
import { PdfEditorWorkspace } from "./PdfEditorWorkspace";
import { ProtectUnlockWorkspace } from "./ProtectUnlockWorkspace";
import { SignPdfWorkspace } from "./SignPdfWorkspace";
import { VisualPagesWorkspace } from "./VisualPagesWorkspace";
import { WatermarkWorkspace } from "./WatermarkWorkspace";

type PdfCategory = "Organize" | "Optimize" | "Convert" | "Edit" | "Security";

interface PdfToolDef {
  id: string;
  category: PdfCategory;
  name: string;
  description: string;
  actionLabel: string;
  multiple?: boolean;
  minFiles?: number;
  accept: string;
  formatsLabel: string;
  icon: React.ComponentType<{ className?: string }>;
  accent: string;
}

const PDF_TOOLS: PdfToolDef[] = [
  { id: "merge", category: "Organize", name: "Merge PDF", description: "Combine multiple PDFs in the exact order you choose.", actionLabel: "Merge PDFs", multiple: true, minFiles: 2, accept: "application/pdf", formatsLabel: "PDF", icon: Combine, accent: "bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400" },
  { id: "split", category: "Organize", name: "Split PDF", description: "Extract selected pages, split by ranges, or every page.", actionLabel: "Split PDF", accept: "application/pdf", formatsLabel: "PDF", icon: Scissors, accent: "bg-orange-50 text-orange-600 dark:bg-orange-950/60 dark:text-orange-400" },
  { id: "organize", category: "Organize", name: "Organize PDF", description: "Reorder, rotate, duplicate, delete, or add blank pages.", actionLabel: "Save Organized PDF", accept: "application/pdf", formatsLabel: "PDF", icon: Layers, accent: "bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400" },
  { id: "rotate", category: "Organize", name: "Rotate PDF", description: "Rotate individual pages, selected pages, or all pages.", actionLabel: "Rotate PDF", accept: "application/pdf", formatsLabel: "PDF", icon: RotateCw, accent: "bg-sky-50 text-sky-600 dark:bg-sky-950/60 dark:text-sky-400" },
  { id: "compress", category: "Optimize", name: "Compress PDF", description: "Reduce PDF size with real size-reduction reporting.", actionLabel: "Compress PDF", accept: "application/pdf", formatsLabel: "PDF", icon: Minimize2, accent: "bg-violet-50 text-violet-600 dark:bg-violet-950/60 dark:text-violet-400" },
  { id: "pdf-to-word", category: "Convert", name: "PDF to Word", description: "Convert PDF to DOCX with diagrams, tables, or OCR.", actionLabel: "Convert to Word", multiple: true, accept: "application/pdf", formatsLabel: "PDF (Batch)", icon: FileText, accent: "bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400" },
  { id: "pdf-to-excel", category: "Convert", name: "PDF to Excel", description: "Extract PDF tables to structured XLSX sheets or OCR.", actionLabel: "Convert to Excel", multiple: true, accept: "application/pdf", formatsLabel: "PDF (Batch)", icon: FileSpreadsheet, accent: "bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400" },
  { id: "pdf-to-powerpoint", category: "Convert", name: "PDF to PowerPoint", description: "Turn PDF pages into editable or visual PPTX slides.", actionLabel: "Convert to PowerPoint", multiple: true, accept: "application/pdf", formatsLabel: "PDF (Batch)", icon: Presentation, accent: "bg-orange-50 text-orange-600 dark:bg-orange-950/60 dark:text-orange-400" },
  { id: "pdf-to-jpg", category: "Convert", name: "PDF to JPG / PNG", description: "Convert pages to images or extract embedded PDF images.", actionLabel: "Convert to Images", multiple: true, accept: "application/pdf", formatsLabel: "PDF (Batch)", icon: ImageIcon, accent: "bg-sky-50 text-sky-600 dark:bg-sky-950/60 dark:text-sky-400" },
  { id: "images-to-pdf", category: "Convert", name: "Images to PDF", description: "Reorder, rotate, and combine JPG/PNG/WebP into PDF.", actionLabel: "Create PDF", multiple: true, accept: "image/jpeg,image/png,image/webp", formatsLabel: "JPG, PNG, WebP", icon: ImageIcon, accent: "bg-amber-50 text-amber-600 dark:bg-amber-950/60 dark:text-amber-400" },
  { id: "word-to-pdf", category: "Convert", name: "Word to PDF", description: "Convert Word documents into PDF with page & margin controls.", actionLabel: "Convert to PDF", multiple: true, accept: ".doc,.docx,.odt,.rtf", formatsLabel: "DOC/DOCX/ODT/RTF", icon: FileText, accent: "bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400" },
  { id: "excel-to-pdf", category: "Convert", name: "Excel to PDF", description: "Preview sheets, pick fit-to-page options, and export PDF.", actionLabel: "Convert to PDF", multiple: true, accept: ".xls,.xlsx,.ods", formatsLabel: "XLS/XLSX/ODS", icon: FileSpreadsheet, accent: "bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400" },
  { id: "powerpoint-to-pdf", category: "Convert", name: "PowerPoint to PDF", description: "Convert selected presentation slides into PDF.", actionLabel: "Convert to PDF", multiple: true, accept: ".ppt,.pptx,.odp", formatsLabel: "PPT/PPTX/ODP", icon: Presentation, accent: "bg-orange-50 text-orange-600 dark:bg-orange-950/60 dark:text-orange-400" },
  { id: "html-to-pdf", category: "Convert", name: "HTML to PDF", description: "Convert webpages (URL), HTML files, or HTML markup to PDF.", actionLabel: "Convert HTML to PDF", multiple: true, accept: ".html,.htm,text/html", formatsLabel: "HTML / URL", icon: FileCode2, accent: "bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400" },
  { id: "pdf-to-pdfa", category: "Convert", name: "PDF to PDF/A", description: "Convert PDF to ISO archival PDF/A-1b, 2b, or 3b format.", actionLabel: "Convert to PDF/A", multiple: true, accept: "application/pdf", formatsLabel: "PDF (Batch)", icon: FileCheck2, accent: "bg-teal-50 text-teal-600 dark:bg-teal-950/60 dark:text-teal-400" },
  { id: "edit", category: "Edit", name: "Edit PDF", description: "Full interactive PDF editor with thumbnails, text, shapes & undo/redo.", actionLabel: "Open Editor", accept: "application/pdf", formatsLabel: "PDF", icon: Type, accent: "bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400" },
  { id: "watermark", category: "Edit", name: "Watermark PDF", description: "Stamp text or image watermarks with live page preview.", actionLabel: "Add Watermark", accept: "application/pdf", formatsLabel: "PDF", icon: Stamp, accent: "bg-amber-50 text-amber-600 dark:bg-amber-950/60 dark:text-amber-400" },
  { id: "page-numbers", category: "Edit", name: "Page Numbers", description: "6-position numbering, formats, skip first page & live preview.", actionLabel: "Add Page Numbers", accept: "application/pdf", formatsLabel: "PDF", icon: Hash, accent: "bg-sky-50 text-sky-600 dark:bg-sky-950/60 dark:text-sky-400" },
  { id: "sign", category: "Security", name: "Sign PDF", description: "Draw, type, or upload a signature and place it on the page.", actionLabel: "Sign PDF", accept: "application/pdf", formatsLabel: "PDF", icon: PenTool, accent: "bg-rose-50 text-rose-600 dark:bg-rose-950/60 dark:text-rose-400" },
  { id: "protect", category: "Security", name: "Protect PDF", description: "Encrypt PDF with AES-256 password & strength indicator.", actionLabel: "Protect PDF", accept: "application/pdf", formatsLabel: "PDF", icon: Lock, accent: "bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400" },
  { id: "unlock", category: "Security", name: "Unlock PDF", description: "Remove password protection using an authorized password.", actionLabel: "Unlock PDF", accept: "application/pdf", formatsLabel: "PDF", icon: Unlock, accent: "bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400" },
];

const CATEGORIES: Array<"All" | PdfCategory> = ["All", "Organize", "Optimize", "Convert", "Edit", "Security"];

const BATCH_CAPABLE_TOOLS = new Set([
  "pdf-to-word",
  "pdf-to-excel",
  "pdf-to-powerpoint",
  "pdf-to-jpg",
  "word-to-pdf",
  "excel-to-pdf",
  "powerpoint-to-pdf",
  "html-to-pdf",
  "pdf-to-pdfa",
  "compress",
  "rotate",
]);

const BATCH_SESSION_KEY = "fms_active_batch_id";
const CHUNK_UPLOAD_THRESHOLD_BYTES = 5 * 1024 * 1024;
const TERMINAL_BATCH_STATES = new Set(["completed", "partial", "failed", "cancelled"]);

function buildStages(uploadPct: number | null, backendPct: number | null): ProcessingStage[] {
  const uploaded = uploadPct === 100;
  const pct = backendPct ?? 0;
  return [
    { id: "val", label: "File validation & upload", state: uploaded ? "completed" : "active" },
    { id: "read", label: "Reading document structure", state: pct >= 10 ? "completed" : uploaded ? "active" : "pending" },
    { id: "apply", label: "Applying requested operation", state: pct >= 70 ? "completed" : pct >= 10 ? "active" : "pending" },
    { id: "prep", label: "Validating output & preparing download", state: pct >= 100 ? "completed" : pct >= 70 ? "active" : "pending" },
  ];
}

export const PdfToolsWorkspace: React.FC = () => {
  const [category, setCategory] = useState<"All" | PdfCategory>("All");
  const [search, setSearch] = useState("");
  const [selectedTool, setSelectedTool] = useState<PdfToolDef | null>(null);
  const [chainedFile, setChainedFile] = useState<File | null>(null);
  const [recentTools, setRecentTools] = useState<string[]>([]);

  // Shared state for Conversion / Merge / Compress
  const [files, setFiles] = useState<File[]>([]);
  const [imgRotations, setImgRotations] = useState<number[]>([]);
  const [inspectInfo, setInspectInfo] = useState<PdfInspectResult | null>(null);
  const cancelledRef = useRef(false);

  const [phase, setPhase] = useState<"configure" | "processing" | "result" | "error">("configure");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [backendPct, setBackendPct] = useState<number | null>(null);
  const [errorMsg, setErrorMsg] = useState("");
  const [job, setJob] = useState<PdfJobStatus | null>(null);
  const [previewResultUrl, setPreviewResultUrl] = useState<string | null>(null);
  const [docxPreview, setDocxPreview] = useState<DocxPreviewResult | null>(null);
  const [xlsxPreview, setXlsxPreview] = useState<XlsxPreviewResult | null>(null);
  const [pptxPreview, setPptxPreview] = useState<PptxPreviewResult | null>(null);
  const [imagePreviewOpen, setImagePreviewOpen] = useState(false);
  const [settingsMode, setSettingsMode] = useState<"simple" | "advanced">("simple");
  const [activeBatch, setActiveBatch] = useState<BatchStatus | null>(null);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchImagePreviewUrls, setBatchImagePreviewUrls] = useState<string[]>([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewLoadingTaskId, setPreviewLoadingTaskId] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState("");
  const batchPollRef = useRef<number | null>(null);

  // Tool-specific settings
  const [quality, setQuality] = useState("recommended");
  const [useOcr, setUseOcr] = useState(false);
  const [autoOcr, setAutoOcr] = useState(true);
  const [conversionMode, setConversionMode] = useState<"advanced" | "visual_replica" | "editable">("advanced");
  const [preserveDiagrams, setPreserveDiagrams] = useState(true);
  const [preserveTables, setPreserveTables] = useState(true);
  const [preserveImages, setPreserveImages] = useState(true);
  const [preserveLayout, setPreserveLayout] = useState(true);
  const [fixFormatting, setFixFormatting] = useState(true);
  const [compactLayout, setCompactLayout] = useState(true);
  const [aiEnhance, setAiEnhance] = useState(true);
  const [mergeSheets, setMergeSheets] = useState(false);
  const [pptxMode, setPptxMode] = useState<"hybrid" | "visual">("hybrid");
  const [jpgMode, setJpgMode] = useState<"pages" | "extract">("pages");
  const [htmlInputMode, setHtmlInputMode] = useState<"file" | "url" | "code">("file");
  const [htmlUrl, setHtmlUrl] = useState("");
  const [htmlContent, setHtmlContent] = useState("");
  const [pdfaLevel, setPdfaLevel] = useState<"1b" | "2b" | "3b">("2b");
  const [flattenAnnotations, setFlattenAnnotations] = useState(true);
  const [ranges, setRanges] = useState("");
  const [dpi, setDpi] = useState("150");
  const [imageFormat, setImageFormat] = useState("jpg");
  const [imageQuality, setImageQuality] = useState(88);
  const [pageSize, setPageSize] = useState("a4");
  const [orientation, setOrientation] = useState("portrait");
  const [margin, setMargin] = useState(24);
  const [separatePdfs, setSeparatePdfs] = useState(false);
  const [ocrSearchable, setOcrSearchable] = useState(false);
  const [selectedSheets, setSelectedSheets] = useState<string[]>([]);
  const [fitColumns, setFitColumns] = useState(false);
  const [fitPage, setFitPage] = useState(false);
  const [slideRanges, setSlideRanges] = useState("");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return PDF_TOOLS.filter(
      (t) =>
        (category === "All" || t.category === category) &&
        (!q || `${t.name} ${t.description} ${t.category}`.toLowerCase().includes(q))
    );
  }, [category, search]);

  const recordRecent = (id: string) => {
    setRecentTools((prev) => [id, ...prev.filter((x) => x !== id)].slice(0, 4));
  };

  const stopBatchPolling = () => {
    if (batchPollRef.current !== null) {
      window.clearTimeout(batchPollRef.current);
      batchPollRef.current = null;
    }
  };

  const syncBatchQueryParam = (batchId: string | null) => {
    try {
      const url = new URL(window.location.href);
      if (batchId) {
        url.searchParams.set("batch", batchId);
        sessionStorage.setItem(BATCH_SESSION_KEY, batchId);
      } else {
        url.searchParams.delete("batch");
        sessionStorage.removeItem(BATCH_SESSION_KEY);
      }
      window.history.replaceState({}, "", url.toString());
    } catch {
      // Ignore history errors in restricted test environments
    }
  };

  const pollBatchUntilTerminal = (batchId: string) => {
    stopBatchPolling();
    const tick = async () => {
      if (cancelledRef.current) return;
      try {
        const latest = await getBatch(batchId);
        setActiveBatch(latest);
        if (!TERMINAL_BATCH_STATES.has(latest.status)) {
          batchPollRef.current = window.setTimeout(tick, 900);
        }
      } catch {
        // Keep last snapshot if transient network glitch; stop polling if expired/missing
      }
    };
    batchPollRef.current = window.setTimeout(tick, 900);
  };

  useEffect(() => {
    let savedId = "";
    try {
      savedId = new URLSearchParams(window.location.search).get("batch") || sessionStorage.getItem(BATCH_SESSION_KEY) || "";
    } catch {
      savedId = "";
    }
    if (!savedId) return;
    let alive = true;
    getBatch(savedId)
      .then((b) => {
        if (!alive) return;
        const toolDef = PDF_TOOLS.find((t) => t.id === b.tool);
        if (toolDef) {
          setSelectedTool(toolDef);
        }
        setActiveBatch(b);
        setPhase("result");
        if (!TERMINAL_BATCH_STATES.has(b.status)) {
          cancelledRef.current = false;
          pollBatchUntilTerminal(b.batch_id);
        }
      })
      .catch(() => {
        syncBatchQueryParam(null);
      });
    return () => {
      alive = false;
      stopBatchPolling();
    };
  }, []);

  const clearPreviews = () => {
    setDocxPreview(null);
    setXlsxPreview(null);
    setPptxPreview(null);
    setImagePreviewOpen(false);
    setPreviewError("");
    setBatchImagePreviewUrls([]);
    if (previewResultUrl) {
      URL.revokeObjectURL(previewResultUrl);
      setPreviewResultUrl(null);
    }
  };

  const resetToolState = () => {
    cancelledRef.current = true;
    stopBatchPolling();
    syncBatchQueryParam(null);
    setFiles([]);
    setImgRotations([]);
    setInspectInfo(null);
    setPhase("configure");
    setUploadPct(null);
    setBackendPct(null);
    setErrorMsg("");
    setJob(null);
    setActiveBatch(null);
    clearPreviews();
  };

  const handleSelectTool = (tool: PdfToolDef, prefillFile: File | null = null) => {
    resetToolState();
    setSelectedTool(tool);
    setChainedFile(prefillFile);
    if (prefillFile) {
      setFiles([prefillFile]);
    }
    recordRecent(tool.id);
  };

  const handleChainToTool = (nextToolId: string, nextFile: File) => {
    const target = PDF_TOOLS.find((t) => t.id === nextToolId);
    if (!target) return;
    handleSelectTool(target, nextFile);
  };

  // Inspect single uploaded file for metadata/thumbnails/sheets
  useEffect(() => {
    if (!selectedTool || !files.length || selectedTool.id === "merge" || selectedTool.id === "images-to-pdf") {
      setInspectInfo(null);
      return;
    }
    if (["edit", "page-numbers", "protect", "unlock", "sign", "watermark", "split", "organize", "rotate"].includes(selectedTool.id)) {
      return;
    }
    let alive = true;
    inspectFile(files[0], 72)
      .then((info) => {
        if (!alive) return;
        setInspectInfo(info);
        if (info.sheets) {
          setSelectedSheets(info.sheets.map((s) => s.title));
        }
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [selectedTool, files]);

  // Route specialized tools to their dedicated studio workspaces
  if (selectedTool) {
    const back = () => {
      resetToolState();
      setSelectedTool(null);
    };
    if (selectedTool.id === "edit") return <PdfEditorWorkspace initialFile={chainedFile} onBack={back} onChain={handleChainToTool} />;
    if (selectedTool.id === "page-numbers") return <PageNumbersWorkspace initialFile={chainedFile} onBack={back} onChain={handleChainToTool} />;
    if (selectedTool.id === "protect" || selectedTool.id === "unlock") return <ProtectUnlockWorkspace mode={selectedTool.id} initialFile={chainedFile} onBack={back} />;
    if (selectedTool.id === "sign") return <SignPdfWorkspace initialFile={chainedFile} onBack={back} onChain={handleChainToTool} />;
    if (selectedTool.id === "watermark") return <WatermarkWorkspace initialFile={chainedFile} onBack={back} onChain={handleChainToTool} />;
    if (selectedTool.id === "split" || selectedTool.id === "organize" || selectedTool.id === "rotate") {
      return <VisualPagesWorkspace mode={selectedTool.id} initialFile={chainedFile} onBack={back} onChain={handleChainToTool} />;
    }
  }

  const handleReorder = (from: number, to: number) => {
    setFiles((prev) => {
      const next = [...prev];
      const [moved] = next.splice(from, 1);
      next.splice(to, 0, moved);
      return next;
    });
    setImgRotations((prev) => {
      if (!prev.length) return prev;
      const next = [...prev];
      const [moved] = next.splice(from, 1);
      next.splice(to, 0, moved);
      return next;
    });
  };

  const handleProcess = async () => {
    if (!selectedTool) return;
    const isHtmlUrlOrCode = selectedTool.id === "html-to-pdf" && (htmlInputMode === "url" || htmlInputMode === "code");
    if (!isHtmlUrlOrCode && !files.length) return;
    if (selectedTool.minFiles && files.length < selectedTool.minFiles) {
      setPhase("error");
      setErrorMsg(`Please upload at least ${selectedTool.minFiles} files for ${selectedTool.name}.`);
      return;
    }

    cancelledRef.current = false;
    setPhase("processing");
    setUploadPct(0);
    setBackendPct(null);
    setErrorMsg("");

    try {
      const form = new FormData();
      if (!isHtmlUrlOrCode) {
        files.forEach((f) => form.append("files", f));
      }
      if (selectedTool.id === "compress") form.append("quality", quality);
      if (selectedTool.id === "pdf-to-word") {
        form.append("use_ocr", String(useOcr));
        form.append("auto_ocr", String(autoOcr));
        form.append("conversion_mode", conversionMode);
        form.append("preserve_diagrams", String(preserveDiagrams && preserveImages));
        form.append("preserve_tables", String(preserveTables));
        form.append("preserve_images", String(preserveImages));
        form.append("preserve_layout", String(preserveLayout));
        form.append("fix_formatting", String(fixFormatting));
        form.append("compact_layout", String(compactLayout));
        form.append("ai_enhance", String(aiEnhance));
      }
      if ((selectedTool.id === "pdf-to-excel" || selectedTool.id === "pdf-to-jpg" || selectedTool.id === "pdf-to-powerpoint") && ranges.trim()) {
        form.append("ranges", ranges.trim());
      }
      if (selectedTool.id === "pdf-to-excel") {
        form.append("merge_sheets", String(mergeSheets));
        form.append("use_ocr", String(useOcr));
        form.append("ai_enhance", String(aiEnhance));
      }
      if (selectedTool.id === "pdf-to-powerpoint") {
        form.append("pptx_mode", pptxMode);
        form.append("use_ocr", String(useOcr));
        form.append("ai_enhance", String(aiEnhance));
      }
      if (selectedTool.id === "pdf-to-jpg") {
        form.append("dpi", dpi);
        form.append("image_format", imageFormat);
        form.append("image_quality", String(imageQuality));
        form.append("jpg_mode", jpgMode);
      }
      if (selectedTool.id === "html-to-pdf") {
        if (htmlInputMode === "url") form.append("html_url", htmlUrl.trim());
        if (htmlInputMode === "code") form.append("html_content", htmlContent);
        form.append("page_size", pageSize);
        form.append("orientation", orientation);
        form.append("margin", String(margin));
        form.append("ai_enhance", String(aiEnhance));
      }
      if (selectedTool.id === "pdf-to-pdfa") {
        form.append("pdfa_level", pdfaLevel);
        form.append("flatten_annotations", String(flattenAnnotations));
      }
      if (selectedTool.id === "images-to-pdf") {
        form.append("page_size", pageSize);
        form.append("orientation", orientation);
        form.append("margin", String(margin));
        form.append("separate_pdfs", String(separatePdfs));
        form.append("ai_enhance", String(aiEnhance));
        form.append("ocr_searchable", String(ocrSearchable));
        if (imgRotations.length) form.append("rotations", JSON.stringify(imgRotations));
      }
      if (["word-to-pdf", "excel-to-pdf", "powerpoint-to-pdf"].includes(selectedTool.id)) {
        form.append("page_size", pageSize);
        form.append("orientation", orientation);
        form.append("margin", String(margin));
        form.append("ai_enhance", String(aiEnhance));
        if (selectedTool.id === "excel-to-pdf") {
          if (selectedSheets.length) form.append("sheet_names", selectedSheets.join(","));
          form.append("fit_columns", String(fitColumns));
          form.append("fit_page", String(fitPage));
        }
        if (selectedTool.id === "powerpoint-to-pdf" && slideRanges.trim()) {
          form.append("slide_ranges", slideRanges.trim());
        }
      }

      const useBatchMode =
        BATCH_CAPABLE_TOOLS.has(selectedTool.id) &&
        !isHtmlUrlOrCode &&
        (files.length > 1 || files.some((f) => f.size > CHUNK_UPLOAD_THRESHOLD_BYTES));

      if (useBatchMode) {
        const directFiles: File[] = [];
        const stagedItems: Array<{ staged_key: string; filename: string }> = [];
        const chunkTargets = files.filter((f) => f.size > CHUNK_UPLOAD_THRESHOLD_BYTES);

        if (chunkTargets.length > 0) {
          let completedChunks = 0;
          for (const f of files) {
            if (f.size > CHUNK_UPLOAD_THRESHOLD_BYTES) {
              const staged = await uploadFileChunked(selectedTool.id, f, 2 * 1024 * 1024, (pct) => {
                const overall = Math.round(((completedChunks + pct / 100) / Math.max(1, files.length)) * 100);
                setUploadPct(overall);
              });
              stagedItems.push(staged);
              completedChunks += 1;
            } else {
              directFiles.push(f);
            }
          }
        } else {
          directFiles.push(...files);
        }

        const batchForm = new FormData();
        batchForm.append("tool", selectedTool.id);
        directFiles.forEach((f) => batchForm.append("files", f));
        if (stagedItems.length > 0) {
          batchForm.append("staged_items", JSON.stringify(stagedItems));
        }
        // Mirror active tool settings into batch form
        for (const [k, v] of form.entries()) {
          if (k !== "files") {
            batchForm.append(k, v);
          }
        }
        setUploadPct(100);
        const created = await createBatch(batchForm);
        setActiveBatch(created);
        syncBatchQueryParam(created.batch_id);
        setPhase("result");
        if (!TERMINAL_BATCH_STATES.has(created.status)) {
          pollBatchUntilTerminal(created.batch_id);
        }
        return;
      }

      const done = await runPdfJob(selectedTool.id, form, {
        onUploadProgress: setUploadPct,
        onBackendProgress: setBackendPct,
        isCancelled: () => cancelledRef.current,
      });
      setJob(done);
      setPhase("result");
    } catch (err: any) {
      if (err?.message === "CANCELLED" || cancelledRef.current) return;
      setPhase("error");
      setErrorMsg(err?.message || "Could not process document.");
    }
  };

  // DASHBOARD VIEW
  if (!selectedTool) {
    const groups: PdfCategory[] = ["Organize", "Optimize", "Convert", "Edit", "Security"];
    return (
      <div className="mx-auto max-w-[1160px] space-y-6">
        <div className="vts-card flex flex-col justify-between gap-3 p-3.5 shadow-sm sm:flex-row sm:items-center">
          <div className="relative flex-1 sm:max-w-xs">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search FMS PDF tools…"
              className="w-full rounded-xl border border-[#d9dce1] bg-[#ecf0f5]/60 py-1.5 pl-9 pr-3 text-xs outline-none focus:border-[#0463c2] dark:border-slate-700 dark:bg-slate-800"
            />
          </div>
          <div className="flex flex-wrap gap-1.5">
            {CATEGORIES.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setCategory(cat)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  category === cat
                    ? "bg-[#0463c2] text-white shadow-sm ring-1 ring-[#ff9800]/70"
                    : "text-[#0d4073] hover:bg-[#d6e5f5]/60 dark:text-slate-300 dark:hover:bg-[#205081]/50"
                }`}
              >
                {cat}
              </button>
            ))}
          </div>
        </div>

        {recentTools.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1 font-semibold text-[#3a5999] dark:text-sky-300">
              <Clock className="h-3.5 w-3.5 text-[#ff9800]" /> Recent in session:
            </span>
            {recentTools.map((id) => {
              const t = PDF_TOOLS.find((x) => x.id === id);
              if (!t) return null;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => handleSelectTool(t)}
                  className="rounded-lg border border-[#d9dce1] bg-white px-2.5 py-1 font-semibold text-[#0d4073] hover:border-[#0463c2] dark:border-slate-700 dark:bg-[#0b223d] dark:text-slate-200"
                >
                  {t.name}
                </button>
              );
            })}
          </div>
        )}

        {groups.map((grp) => {
          const items = filtered.filter((t) => t.category === grp);
          if (!items.length) return null;
          return (
            <section key={grp} className="space-y-3">
              <div className="space-y-1">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-extrabold uppercase tracking-wider text-[#3a5999] dark:text-sky-300">
                    {grp}
                  </h3>
                  <span className="text-xs font-semibold text-[#0d4073]/70 dark:text-slate-400">{items.length} tools</span>
                </div>
                <div className="vts-divider" />
              </div>
              <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
                {items.map((tool) => {
                  const Icon = tool.icon;
                  return (
                    <button
                      key={tool.id}
                      type="button"
                      onClick={() => handleSelectTool(tool)}
                      className="vts-card group flex flex-col justify-between p-4 text-left shadow-sm transition hover:-translate-y-0.5 hover:shadow-md"
                    >
                      <div>
                        <div className={`flex h-10 w-10 items-center justify-center rounded-xl ${tool.accent}`}>
                          <Icon className="h-5 w-5" />
                        </div>
                        <h4 className="mt-3 text-sm font-bold text-[#0d4073] group-hover:text-[#0463c2] dark:text-slate-100 dark:group-hover:text-sky-300">
                          {tool.name}
                        </h4>
                        <p className="mt-1 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                          {tool.description}
                        </p>
                      </div>
                      <div className="mt-3 flex items-center justify-between border-t border-[#ff9800]/60 pt-2.5 text-[11px]">
                        <span className="font-medium text-slate-400">{tool.formatsLabel}</span>
                        <span className="inline-flex items-center gap-1 font-semibold text-[#0463c2] dark:text-sky-300">
                          Open <ArrowRight className="h-3 w-3 transition group-hover:translate-x-0.5" />
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          );
        })}
      </div>
    );
  }

  const totalInputBytes = files.reduce((sum, f) => sum + f.size, 0);
  const pdfChainOptions: ChainOption[] =
    job?.result_count === 1 && (job.result_types?.[0] || "").includes("pdf")
      ? [
          { toolId: "compress", label: "Compress PDF" },
          { toolId: "page-numbers", label: "Page Numbers" },
          { toolId: "watermark", label: "Watermark" },
          { toolId: "protect", label: "Protect PDF" },
        ]
      : [];

  return (
    <ToolWorkspaceShell
      sectionLabel="FMS Tools"
      toolTitle={selectedTool.name}
      toolDescription={selectedTool.description}
      onBackToHome={() => {
        resetToolState();
        setSelectedTool(null);
      }}
      centerContent={
        selectedTool.id === "html-to-pdf" && htmlInputMode !== "file" ? (
          <div className="vts-card space-y-4 p-5 shadow-sm">
            {htmlInputMode === "url" ? (
              <label className="block text-xs font-semibold">
                Public Webpage URL
                <input
                  type="url"
                  value={htmlUrl}
                  onChange={(e) => setHtmlUrl(e.target.value)}
                  placeholder="https://example.com"
                  className="mt-1.5 w-full rounded-xl border border-[#d9dce1] bg-[#ecf0f5]/50 px-3 py-2.5 text-sm outline-none focus:border-[#0463c2] dark:border-slate-700 dark:bg-slate-800"
                />
              </label>
            ) : (
              <label className="block text-xs font-semibold">
                HTML Source Code
                <textarea
                  rows={12}
                  value={htmlContent}
                  onChange={(e) => setHtmlContent(e.target.value)}
                  placeholder="<h1>Invoice #101</h1><p>Paste HTML markup here...</p>"
                  className="mt-1.5 w-full rounded-xl border border-[#d9dce1] bg-[#ecf0f5]/50 p-3 font-mono text-xs outline-none focus:border-[#0463c2] dark:border-slate-700 dark:bg-slate-800"
                />
              </label>
            )}
          </div>
        ) : files.length === 0 ? (
          <FileUploadZone
            accept={selectedTool.accept}
            multiple={Boolean(selectedTool.multiple)}
            formatsLabel={selectedTool.formatsLabel}
            maxSizeLabel="Max 100 MB per file"
            title={`Select files for ${selectedTool.name}`}
            onFilesSelected={(incoming) => {
              setFiles(incoming);
              setImgRotations(incoming.map(() => 0));
              setPhase("configure");
            }}
          />
        ) : (
          <div className="space-y-4">
            <FileList
              files={files}
              accept={selectedTool.accept}
              allowAddMore={Boolean(selectedTool.multiple)}
              allowReorder={selectedTool.id === "merge" || selectedTool.id === "images-to-pdf"}
              onAddMore={(more) => {
                setFiles((prev) => [...prev, ...more]);
                setImgRotations((prev) => [...prev, ...more.map(() => 0)]);
              }}
              onReorder={handleReorder}
              onRemove={(idx) => {
                setFiles((prev) => prev.filter((_, i) => i !== idx));
                setImgRotations((prev) => prev.filter((_, i) => i !== idx));
              }}
            />

            {/* Per-image rotation controls for Images to PDF */}
            {selectedTool.id === "images-to-pdf" && files.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {files.map((f, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() =>
                      setImgRotations((prev) =>
                        prev.map((r, i) => (i === idx ? (r + 90) % 360 : r))
                      )
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium hover:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
                  >
                    <RotateCw className="h-3 w-3 text-blue-600" />
                    Rotate {f.name.slice(0, 14)} ({imgRotations[idx] || 0}°)
                  </button>
                ))}
              </div>
            )}

            {/* Excel worksheet preview */}
            {inspectInfo?.sheets && inspectInfo.sheets.length > 0 && (
              <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
                <p className="text-xs font-bold text-slate-600 dark:text-slate-300">
                  Workbook Preview ({inspectInfo.sheets[0].title})
                </p>
                <div className="max-h-44 overflow-auto text-[11px]">
                  <table className="w-full border-collapse text-left">
                    <tbody>
                      {inspectInfo.sheets[0].preview.map((row, ri) => (
                        <tr key={ri} className="border-b border-slate-100 dark:border-slate-800">
                          {row.map((cell, ci) => (
                            <td key={ci} className="px-2 py-1">{cell}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {inspectInfo?.page_count !== undefined && (
              <div className="space-y-2">
                <div className="rounded-xl bg-slate-100 px-3.5 py-2 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                  Detected <strong>{inspectInfo.page_count}</strong> page(s)
                  {selectedTool.id === "pdf-to-powerpoint" ? ` (${inspectInfo.page_count} slides will be generated)` : ""}
                  {files.length > 1 ? ` · Batch mode: ${files.length} files queued` : ""}
                </div>
                {inspectInfo.is_scanned_likely && ["pdf-to-word", "pdf-to-excel", "pdf-to-powerpoint"].includes(selectedTool.id) && !useOcr && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#ff9800] bg-amber-50 px-3.5 py-2 text-xs text-amber-900 dark:bg-amber-950/50 dark:text-amber-200">
                    <span>
                      <strong>Scanned PDF detected:</strong> Low selectable text found. Switch to <strong>OCR</strong> mode for accurate text/table recognition.
                    </span>
                    <button
                      type="button"
                      onClick={() => setUseOcr(true)}
                      className="rounded-lg bg-[#0463c2] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#0d4073]"
                    >
                      Enable OCR
                    </button>
                  </div>
                )}
              </div>
            )}

            {inspectInfo?.slide_count !== undefined && (
              <div className="rounded-xl bg-slate-100 px-3.5 py-2 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                Detected <strong>{inspectInfo.slide_count}</strong> slides in presentation
              </div>
            )}

            <DocumentPreview files={files} />
          </div>
        )
      }
      rightPanel={
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold">Tool Settings</h3>
            <div className="inline-flex rounded-lg bg-[#ecf0f5] p-0.5 text-[11px] font-semibold dark:bg-slate-800" role="group" aria-label="Settings complexity mode">
              <button
                type="button"
                onClick={() => setSettingsMode("simple")}
                className={`rounded-md px-2 py-1 transition ${
                  settingsMode === "simple"
                    ? "bg-[#0463c2] text-white shadow-sm"
                    : "text-slate-600 hover:text-[#0d4073] dark:text-slate-300"
                }`}
              >
                Simple
              </button>
              <button
                type="button"
                onClick={() => setSettingsMode("advanced")}
                className={`rounded-md px-2 py-1 transition ${
                  settingsMode === "advanced"
                    ? "bg-[#0463c2] text-white shadow-sm"
                    : "text-slate-600 hover:text-[#0d4073] dark:text-slate-300"
                }`}
              >
                Advanced
              </button>
            </div>
          </div>

          {BATCH_CAPABLE_TOOLS.has(selectedTool.id) && files.length > 1 && (
            <div className="rounded-xl border border-[#d6e5f5] bg-[#f4f8fd] px-3 py-2 text-[11px] font-medium text-[#0d4073] dark:border-[#0d4073] dark:bg-[#0d4073]/30 dark:text-sky-200">
              Batch Mode Active: <strong>{files.length}</strong> files will process independently with ZIP &amp; status report output.
            </div>
          )}

          {selectedTool.id === "merge" && (
            <p className="text-xs text-slate-500">
              Reorder files using the arrows in the file list before merging. At least 2 PDFs are required.
            </p>
          )}

          {selectedTool.id === "compress" && (
            <label className="block text-xs font-medium">
              Compression Level
              <select
                value={quality}
                onChange={(e) => setQuality(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="high">High Compression (downsample images ~96 DPI)</option>
                <option value="recommended">Recommended (balanced ~144 DPI)</option>
                <option value="low">Low Compression (lossless deflate)</option>
              </select>
            </label>
          )}

          {selectedTool.id === "pdf-to-word" && (
            <div className="space-y-3 text-xs">
              <p className="font-semibold text-[#0d4073] dark:text-slate-200">
                Choose Output Format
              </p>

              <div className="space-y-2" role="radiogroup" aria-label="PDF to Word output format">
                <button
                  type="button"
                  role="radio"
                  aria-checked={!useOcr && conversionMode === "advanced"}
                  disabled={useOcr}
                  onClick={() => setConversionMode("advanced")}
                  className={`w-full rounded-xl border p-3 text-left transition disabled:opacity-50 ${
                    !useOcr && conversionMode === "advanced"
                      ? "border-[#0463c2] bg-[#f0f6fd] ring-1 ring-[#0463c2]/30 dark:border-sky-400 dark:bg-[#0d4073]/40"
                      : "border-slate-200 bg-white hover:border-[#0463c2]/60 dark:border-slate-700 dark:bg-slate-900"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-[#0d4073] dark:text-white">
                      1. Editable Word
                    </span>
                    <span className="rounded-full bg-[#0463c2] px-2 py-0.5 text-[10px] font-bold text-white">
                      Recommended
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-600 dark:text-slate-300">
                    Edit text, tables &amp; bullet lists freely. Keeps original colors, shaded boxes, headings, diagrams, page numbers &amp; exact page count.
                  </p>
                </button>

                <button
                  type="button"
                  role="radio"
                  aria-checked={!useOcr && conversionMode === "visual_replica"}
                  disabled={useOcr}
                  onClick={() => setConversionMode("visual_replica")}
                  className={`w-full rounded-xl border p-3 text-left transition disabled:opacity-50 ${
                    !useOcr && conversionMode === "visual_replica"
                      ? "border-[#0463c2] bg-[#f0f6fd] ring-1 ring-[#0463c2]/30 dark:border-sky-400 dark:bg-[#0d4073]/40"
                      : "border-slate-200 bg-white hover:border-[#0463c2]/60 dark:border-slate-700 dark:bg-slate-900"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-[#0d4073] dark:text-white">
                      2. Exact Layout (Looks Like PDF)
                    </span>
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                      Visual Copy
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-600 dark:text-slate-300">
                    Looks identical to the original PDF inside Word (banners, arrows, gradients &amp; diagrams). Best for viewing or printing — pages are image-based.
                  </p>
                </button>
              </div>

              {settingsMode === "advanced" && (
                <>
                  <div className="space-y-2 border-t border-slate-100 pt-2 dark:border-slate-800">
                    <label className="flex items-center gap-2 font-medium">
                      <input type="checkbox" checked={conversionMode === "editable"} disabled={useOcr || conversionMode === "visual_replica"} onChange={(e) => setConversionMode(e.target.checked ? "editable" : "advanced")} />
                      Plain editable style (minimal colors)
                    </label>
                    <label className="flex items-center gap-2 font-medium">
                      <input type="checkbox" checked={autoOcr} disabled={useOcr} onChange={(e) => setAutoOcr(e.target.checked)} />
                      Auto-detect scanned pages (OCR)
                    </label>
                    <label className="flex items-center gap-2 font-medium">
                      <input type="checkbox" checked={preserveTables} disabled={conversionMode === "visual_replica"} onChange={(e) => setPreserveTables(e.target.checked)} />
                      Preserve data tables
                    </label>
                    <label className="flex items-center gap-2 font-medium">
                      <input type="checkbox" checked={preserveImages} disabled={conversionMode === "visual_replica"} onChange={(e) => setPreserveImages(e.target.checked)} />
                      Preserve images &amp; diagrams
                    </label>
                    <label className="flex items-center gap-2 font-medium">
                      <input type="checkbox" checked={preserveLayout} disabled={conversionMode === "visual_replica"} onChange={(e) => setPreserveLayout(e.target.checked)} />
                      Preserve colors, headers, footers &amp; page numbers
                    </label>
                  </div>

                  <div className="space-y-2 border-t border-slate-100 pt-2 dark:border-slate-800">
                    <label className="flex items-center gap-2 font-medium">
                      <input type="checkbox" checked={preserveDiagrams} disabled={useOcr || !preserveImages || conversionMode === "editable"} onChange={(e) => setPreserveDiagrams(e.target.checked)} />
                      High-DPI composite diagram &amp; label baking
                    </label>
                  <label className="flex items-center gap-2 font-medium">
                    <input type="checkbox" checked={fixFormatting} disabled={useOcr} onChange={(e) => setFixFormatting(e.target.checked)} />
                    Fix symbol bullets, subscripts &amp; semantic styles
                  </label>
                  <label className="flex items-center gap-2 font-medium">
                    <input type="checkbox" checked={compactLayout} disabled={useOcr} onChange={(e) => setCompactLayout(e.target.checked)} />
                    Repair clipped tables &amp; remove blank pages
                  </label>
                  <label className="flex items-center gap-2 font-semibold text-[#0463c2] dark:text-sky-300">
                    <input type="checkbox" checked={aiEnhance} onChange={(e) => setAiEnhance(e.target.checked)} />
                    AI + ML Smart Clean &amp; Format
                  </label>
                  <label className="flex items-center gap-2 font-medium">
                    <input type="checkbox" checked={useOcr} onChange={(e) => setUseOcr(e.target.checked)} />
                    Force OCR on all pages
                  </label>
                </div>
                </>
              )}
              <p className="text-[11px] text-slate-500">
                Option 1 is best for editing. Option 2 looks identical to your PDF inside Word.
              </p>
            </div>
          )}

          {selectedTool.id === "pdf-to-excel" && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-1 rounded-xl bg-[#ecf0f5] p-1 font-semibold dark:bg-slate-800">
                <button type="button" onClick={() => setUseOcr(false)} className={`rounded-lg py-1.5 ${!useOcr ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>NO OCR</button>
                <button type="button" onClick={() => setUseOcr(true)} className={`rounded-lg py-1.5 ${useOcr ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>OCR (Scanned)</button>
              </div>
              <label className="block font-medium">
                Page Range (optional)
                <input value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="All pages (or e.g. 1-3)" className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800" />
              </label>
              <label className="flex items-center gap-2 font-medium">
                <input type="checkbox" checked={mergeSheets} onChange={(e) => setMergeSheets(e.target.checked)} />
                One sheet (merge all pages into one tab)
              </label>
              <label className="flex items-center gap-2 font-semibold text-[#0463c2] dark:text-sky-300">
                <input type="checkbox" checked={aiEnhance} onChange={(e) => setAiEnhance(e.target.checked)} />
                AI + ML Table Cleanup &amp; Clean Sheet Naming
              </label>
              <p className="text-[11px] text-slate-500">
                Uses OpenCV grid detection on scanned pages, AI header/sheet structuring, numeric coercion, zebra styling, and auto-fit columns.
              </p>
            </div>
          )}

          {selectedTool.id === "pdf-to-powerpoint" && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-1 rounded-xl bg-[#ecf0f5] p-1 font-semibold dark:bg-slate-800">
                <button type="button" onClick={() => setUseOcr(false)} className={`rounded-lg py-1.5 ${!useOcr ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>NO OCR</button>
                <button type="button" onClick={() => setUseOcr(true)} className={`rounded-lg py-1.5 ${useOcr ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>OCR (Scanned)</button>
              </div>
              <label className="block font-medium">
                Slide Conversion Mode
                <select
                  value={pptxMode}
                  onChange={(e) => setPptxMode(e.target.value as "hybrid" | "visual")}
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                >
                  <option value="hybrid">Smart Hybrid (Editable Text, Tables &amp; Diagrams)</option>
                  <option value="visual">Visual Replica (High-DPI Slide Images)</option>
                </select>
              </label>
              <label className="flex items-center gap-2 font-semibold text-[#0463c2] dark:text-sky-300">
                <input type="checkbox" checked={aiEnhance} onChange={(e) => setAiEnhance(e.target.checked)} />
                AI + ML Clean Slide Structuring &amp; Theme Polish
              </label>
              <label className="block font-medium">
                Page Range (optional)
                <input value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="All pages (or e.g. 1-5)" className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800" />
              </label>
            </div>
          )}

          {selectedTool.id === "pdf-to-jpg" && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-1 rounded-xl bg-[#ecf0f5] p-1 font-semibold dark:bg-slate-800">
                <button type="button" onClick={() => setJpgMode("pages")} className={`rounded-lg py-1.5 ${jpgMode === "pages" ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>Page to Image</button>
                <button type="button" onClick={() => setJpgMode("extract")} className={`rounded-lg py-1.5 ${jpgMode === "extract" ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>Extract Images</button>
              </div>
              <label className="block font-medium">
                Image Format
                <select value={imageFormat} onChange={(e) => setImageFormat(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-800">
                  <option value="jpg">JPG</option>
                  <option value="png">PNG (Lossless)</option>
                </select>
              </label>
              {jpgMode === "pages" && (
                <label className="block font-medium">
                  Resolution (DPI)
                  <select value={dpi} onChange={(e) => setDpi(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-800">
                    <option value="72">72 DPI (Normal / Screen)</option>
                    <option value="150">150 DPI (Standard)</option>
                    <option value="300">300 DPI (High / Print)</option>
                  </select>
                </label>
              )}
              {imageFormat === "jpg" && (
                <label className="block font-medium">
                  JPG Quality ({imageQuality}%)
                  <input type="range" min={40} max={100} value={imageQuality} onChange={(e) => setImageQuality(Number(e.target.value))} className="mt-1 w-full" />
                </label>
              )}
              <label className="block font-medium">
                Page Range (optional)
                <input value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="All pages (or e.g. 1-2)" className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 dark:border-slate-700 dark:bg-slate-800" />
              </label>
            </div>
          )}

          {selectedTool.id === "html-to-pdf" && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-3 gap-1 rounded-xl bg-[#ecf0f5] p-1 font-semibold dark:bg-slate-800">
                <button type="button" onClick={() => setHtmlInputMode("file")} className={`rounded-lg py-1.5 ${htmlInputMode === "file" ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>HTML File</button>
                <button type="button" onClick={() => setHtmlInputMode("url")} className={`rounded-lg py-1.5 ${htmlInputMode === "url" ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>URL</button>
                <button type="button" onClick={() => setHtmlInputMode("code")} className={`rounded-lg py-1.5 ${htmlInputMode === "code" ? "bg-[#0463c2] text-white" : "text-slate-600 dark:text-slate-300"}`}>HTML Code</button>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <label className="block font-medium">
                  Paper Size
                  <select value={pageSize} onChange={(e) => setPageSize(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-800">
                    <option value="a4">A4</option>
                    <option value="letter">Letter</option>
                  </select>
                </label>
                <label className="block font-medium">
                  Orientation
                  <select value={orientation} onChange={(e) => setOrientation(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-800">
                    <option value="portrait">Portrait</option>
                    <option value="landscape">Landscape</option>
                  </select>
                </label>
              </div>
              <label className="block font-medium">
                Margins ({margin}pt)
                <input type="range" min={16} max={72} value={margin} onChange={(e) => setMargin(Number(e.target.value))} className="mt-1 w-full" />
              </label>
              <label className="flex items-center gap-2 font-semibold text-[#0463c2] dark:text-sky-300">
                <input type="checkbox" checked={aiEnhance} onChange={(e) => setAiEnhance(e.target.checked)} />
                AI + ML Clean Print Styling &amp; Script Strip
              </label>
            </div>
          )}

          {selectedTool.id === "pdf-to-pdfa" && (
            <div className="space-y-3 text-xs">
              <label className="block font-medium">
                PDF/A Conformance Level
                <select value={pdfaLevel} onChange={(e) => setPdfaLevel(e.target.value as "1b" | "2b" | "3b")} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-800">
                  <option value="1b">PDF/A-1b (Basic ISO Archival)</option>
                  <option value="2b">PDF/A-2b (Recommended Modern Archival)</option>
                  <option value="3b">PDF/A-3b (Archival + Embedded Files)</option>
                </select>
              </label>
              <label className="flex items-center gap-2 font-medium">
                <input type="checkbox" checked={flattenAnnotations} onChange={(e) => setFlattenAnnotations(e.target.checked)} />
                Flatten interactive annotations for archival safety
              </label>
            </div>
          )}

          {selectedTool.id === "images-to-pdf" && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <label className="block font-medium">
                  Page Size
                  <select value={pageSize} onChange={(e) => setPageSize(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-800">
                    <option value="a4">A4</option>
                    <option value="letter">Letter</option>
                    <option value="original">Original</option>
                  </select>
                </label>
                <label className="block font-medium">
                  Orientation
                  <select value={orientation} onChange={(e) => setOrientation(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-800">
                    <option value="portrait">Portrait</option>
                    <option value="landscape">Landscape</option>
                  </select>
                </label>
              </div>
              <label className="block font-medium">
                Margin ({margin}pt)
                <input type="range" min={0} max={72} value={margin} onChange={(e) => setMargin(Number(e.target.value))} className="mt-1 w-full" />
              </label>
              <label className="flex items-center gap-2 font-medium">
                <input type="checkbox" checked={separatePdfs} onChange={(e) => setSeparatePdfs(e.target.checked)} />
                Generate separate PDFs (ZIP)
              </label>
              <label className="flex items-center gap-2 font-semibold text-[#0463c2] dark:text-sky-300">
                <input type="checkbox" checked={aiEnhance} onChange={(e) => setAiEnhance(e.target.checked)} />
                ML Auto-Deskew, Denoise &amp; Contrast Polish
              </label>
              <label className="flex items-center gap-2 font-medium">
                <input type="checkbox" checked={ocrSearchable} onChange={(e) => setOcrSearchable(e.target.checked)} />
                Make PDF Searchable (Embed OCR Text Layer)
              </label>
            </div>
          )}

          {["word-to-pdf", "excel-to-pdf", "powerpoint-to-pdf"].includes(selectedTool.id) && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <label className="block font-medium">
                  Paper Size
                  <select value={pageSize} onChange={(e) => setPageSize(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-800">
                    <option value="a4">A4</option>
                    <option value="letter">Letter</option>
                  </select>
                </label>
                <label className="block font-medium">
                  Orientation
                  <select value={orientation} onChange={(e) => setOrientation(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-800">
                    <option value="portrait">Portrait</option>
                    <option value="landscape">Landscape</option>
                  </select>
                </label>
              </div>
              <label className="block font-medium">
                Margins ({margin}pt)
                <input type="range" min={18} max={72} value={margin} onChange={(e) => setMargin(Number(e.target.value))} className="mt-1 w-full" />
              </label>
              <label className="flex items-center gap-2 font-semibold text-[#0463c2] dark:text-sky-300">
                <input type="checkbox" checked={aiEnhance} onChange={(e) => setAiEnhance(e.target.checked)} />
                AI + ML Clean Layout, Proportional Tables &amp; Footers
              </label>
              {selectedTool.id === "excel-to-pdf" && (
                <>
                  {inspectInfo?.sheets && (
                    <div className="space-y-1">
                      <span className="font-semibold">Worksheets</span>
                      {inspectInfo.sheets.map((s) => (
                        <label key={s.title} className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={selectedSheets.includes(s.title)}
                            onChange={(e) =>
                              setSelectedSheets((prev) =>
                                e.target.checked ? [...prev, s.title] : prev.filter((x) => x !== s.title)
                              )
                            }
                          />
                          {s.title}
                        </label>
                      ))}
                    </div>
                  )}
                  <label className="flex items-center gap-2 font-medium">
                    <input type="checkbox" checked={fitColumns} onChange={(e) => setFitColumns(e.target.checked)} />
                    Fit all columns on one page
                  </label>
                  <label className="flex items-center gap-2 font-medium">
                    <input type="checkbox" checked={fitPage} onChange={(e) => setFitPage(e.target.checked)} />
                    Fit entire sheet on one page
                  </label>
                </>
              )}
              {selectedTool.id === "powerpoint-to-pdf" && (
                <label className="block font-medium">
                  Slide Range (optional)
                  <input value={slideRanges} onChange={(e) => setSlideRanges(e.target.value)} placeholder="All slides (or e.g. 1-4)" className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 dark:border-slate-700 dark:bg-slate-800" />
                </label>
              )}
            </div>
          )}

          <button
            type="button"
            disabled={
              phase === "processing" ||
              (selectedTool.id === "html-to-pdf"
                ? htmlInputMode === "file"
                  ? !files.length
                  : htmlInputMode === "url"
                  ? !htmlUrl.trim()
                  : !htmlContent.trim()
                : !files.length)
            }
            onClick={handleProcess}
            className="w-full rounded-xl bg-[#0463c2] px-4 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-[#0d4073] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {phase === "processing" ? "Processing…" : selectedTool.actionLabel}
          </button>
        </div>
      }
      bottomContent={
        <>
          {phase === "processing" && (
            <ProcessingTimeline
              stages={buildStages(uploadPct, backendPct)}
              uploadProgress={uploadPct}
              backendProgress={backendPct}
              currentOperation={
                backendPct === null && uploadPct === 100
                  ? "Queued / AI thinking — working on your document, please wait…"
                  : "Working on your document…"
              }
              onCancel={() => {
                cancelledRef.current = true;
                setPhase("configure");
              }}
            />
          )}
          {phase === "result" && activeBatch && (
            <BatchQueuePanel
              batch={activeBatch}
              busy={batchBusy}
              previewLoadingTaskId={previewLoadingTaskId}
              onRetry={async (taskId) => {
                setBatchBusy(true);
                try {
                  cancelledRef.current = false;
                  const updated = await retryBatch(activeBatch.batch_id, taskId);
                  setActiveBatch(updated);
                  if (!TERMINAL_BATCH_STATES.has(updated.status)) {
                    pollBatchUntilTerminal(updated.batch_id);
                  }
                } finally {
                  setBatchBusy(false);
                }
              }}
              onCancel={async (taskId) => {
                setBatchBusy(true);
                try {
                  const updated = await cancelBatch(activeBatch.batch_id, taskId);
                  setActiveBatch(updated);
                } finally {
                  setBatchBusy(false);
                }
              }}
              onPreviewItem={async (item: BatchItemStatus) => {
                clearPreviews();
                setPreviewError("");
                setPreviewLoading(true);
                setPreviewLoadingTaskId(item.task_id);
                try {
                  const outName = (item.result_names?.[0] || "").toLowerCase();
                  const outMime = (item.result_types?.[0] || "").toLowerCase();
                  if (outName.endsWith(".pdf") && item.download_url) {
                    const res = await fetch(item.download_url);
                    const blob = await res.blob();
                    setPreviewResultUrl(URL.createObjectURL(blob));
                  } else if (outName.endsWith(".docx") && item.preview_url) {
                    setDocxPreview(await previewBatchItemDocx(item.preview_url));
                  } else if (outName.endsWith(".xlsx") && item.preview_url) {
                    setXlsxPreview(await previewBatchItemStructured<XlsxPreviewResult>(item.preview_url));
                  } else if (outName.endsWith(".pptx") && item.preview_url) {
                    setPptxPreview(await previewBatchItemStructured<PptxPreviewResult>(item.preview_url));
                  } else if (outMime.startsWith("image/")) {
                    setBatchImagePreviewUrls(item.item_urls?.length ? item.item_urls : item.download_url ? [item.download_url] : []);
                    setImagePreviewOpen(true);
                  }
                } catch (err: any) {
                  setPreviewError(err?.message || "Could not load preview.");
                } finally {
                  setPreviewLoading(false);
                  setPreviewLoadingTaskId(null);
                }
              }}
              onNewBatch={resetToolState}
            >
              {previewLoading && (
                <div className="space-y-3 rounded-xl border border-[#d6e5f5] bg-[#f4f8fd] p-5 dark:border-[#0d4073] dark:bg-slate-900/80" role="status" aria-live="polite">
                  <div className="flex items-center gap-2.5 text-xs font-semibold text-[#0463c2] dark:text-sky-300">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Rendering preview… preparing pages, tables &amp; embedded diagrams
                  </div>
                  <div className="space-y-2 animate-pulse">
                    <div className="h-3.5 w-2/5 rounded bg-[#d6e5f5] dark:bg-slate-700" />
                    <div className="h-3 w-full rounded bg-slate-200 dark:bg-slate-800" />
                    <div className="h-3 w-11/12 rounded bg-slate-200 dark:bg-slate-800" />
                    <div className="h-24 w-full rounded-lg bg-slate-200/80 dark:bg-slate-800/80" />
                  </div>
                </div>
              )}
              {previewError && (
                <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-medium text-red-700 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-300">
                  {previewError}
                </div>
              )}
              {previewResultUrl && (
                <iframe src={previewResultUrl} title="Batch PDF Preview" className="h-96 w-full rounded-xl border border-slate-200" />
              )}
              {xlsxPreview && (
                <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950">
                  <div className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                    Excel Workbook Preview ({xlsxPreview.sheet_count} sheet{xlsxPreview.sheet_count === 1 ? "" : "s"})
                  </div>
                  {xlsxPreview.sheets.map((sh) => (
                    <div key={sh.title} className="space-y-1.5">
                      <span className="text-[11px] font-bold uppercase text-slate-500">{sh.title}</span>
                      <div className="max-h-60 overflow-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
                        <table className="w-full border-collapse text-left text-[11px]">
                          <tbody>
                            {sh.rows.map((row, ri) => (
                              <tr key={ri} className={ri === 0 ? "bg-slate-100 font-semibold dark:bg-slate-800" : "border-t border-slate-100 dark:border-slate-800"}>
                                {row.map((cell, ci) => (
                                  <td key={ci} className="border-r border-slate-100 px-2 py-1 dark:border-slate-800">{cell}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {pptxPreview && (
                <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950">
                  <div className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                    PowerPoint Slide Preview ({pptxPreview.slide_count} slides)
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {pptxPreview.slides.map((sl) => (
                      <div key={sl.slide} className="space-y-2 rounded-xl border border-slate-200 bg-white p-3 text-xs dark:border-slate-800 dark:bg-slate-900">
                        <div className="flex items-center justify-between font-semibold text-slate-500">
                          <span>Slide {sl.slide}</span>
                          {sl.table_count > 0 && <span>{sl.table_count} table(s)</span>}
                        </div>
                        {sl.image && <img src={sl.image} alt={`Slide ${sl.slide}`} className="max-h-40 w-full rounded border object-contain" />}
                        {sl.texts.slice(0, 4).map((t, idx) => (
                          <p key={idx} className="line-clamp-2 text-[11px] text-slate-700 dark:text-slate-300">{t}</p>
                        ))}
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {imagePreviewOpen && batchImagePreviewUrls.length > 0 && (
                <div className="grid gap-3 sm:grid-cols-3">
                  {batchImagePreviewUrls.slice(0, 12).map((u, idx) => (
                    <img key={idx} src={u} alt={`Output image ${idx + 1}`} className="w-full rounded-xl border border-slate-200 bg-white object-contain" />
                  ))}
                </div>
              )}
              {docxPreview && (
                <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                    <span className="font-semibold text-slate-700 dark:text-slate-200">Converted Word (DOCX) Preview</span>
                    <span>
                      {docxPreview.paragraph_count} paragraphs · {docxPreview.table_count} tables · {docxPreview.image_count} embedded figures
                    </span>
                  </div>
                  <div
                    className="prose prose-sm max-h-[560px] max-w-none overflow-y-auto rounded-lg border border-slate-200 bg-white p-5 text-slate-900 shadow-inner [&_h1]:text-lg [&_h1]:font-bold [&_h2]:text-base [&_h2]:font-bold [&_h3]:text-sm [&_h3]:font-bold [&_p]:my-1.5 [&_table]:my-3 [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-slate-300 [&_td]:p-2 [&_td]:align-top"
                    dangerouslySetInnerHTML={{ __html: docxPreview.html }}
                  />
                </div>
              )}
            </BatchQueuePanel>
          )}
          {phase === "result" && job?.download_url && (
            <ResultPanel
              originalFilename={files.length > 1 ? `${files.length} files` : files[0]?.name}
              originalSizeBytes={job.original_bytes || totalInputBytes}
              outputFilename={job.result_names?.[0] || "output"}
              processedSizeBytes={job.result_bytes}
              downloadHref={job.download_url}
              itemUrls={job.item_urls?.map((u, i) => ({ url: u, name: job.result_names[i] || `file-${i + 1}` }))}
              chainOptions={pdfChainOptions}
              onChainToTool={async (nextToolId) => {
                if (!job.download_url) return;
                const f = await fetchResultAsFile(job.download_url, job.result_names?.[0] || "output.pdf");
                handleChainToTool(nextToolId, f);
              }}
              previewLoading={previewLoading}
              onPreview={
                (job.result_names?.[0] || "").endsWith(".pdf")
                  ? async () => {
                      clearPreviews();
                      setPreviewError("");
                      setPreviewLoading(true);
                      try {
                        const res = await fetch(job.download_url!);
                        const blob = await res.blob();
                        setPreviewResultUrl(URL.createObjectURL(blob));
                      } catch (err: any) {
                        setPreviewError(err?.message || "Could not load PDF preview.");
                      } finally {
                        setPreviewLoading(false);
                      }
                    }
                  : (job.result_names?.[0] || "").endsWith(".docx")
                  ? async () => {
                      clearPreviews();
                      setPreviewError("");
                      setPreviewLoading(true);
                      try {
                        const prev = await previewJobDocx(job.id);
                        setDocxPreview(prev);
                      } catch (err: any) {
                        setPreviewError(err?.message || "Could not load DOCX preview.");
                      } finally {
                        setPreviewLoading(false);
                      }
                    }
                  : (job.result_names?.[0] || "").endsWith(".xlsx")
                  ? async () => {
                      clearPreviews();
                      setPreviewError("");
                      setPreviewLoading(true);
                      try {
                        const prev = await previewJobStructured<XlsxPreviewResult>(job.id);
                        setXlsxPreview(prev);
                      } catch (err: any) {
                        setPreviewError(err?.message || "Could not load Excel preview.");
                      } finally {
                        setPreviewLoading(false);
                      }
                    }
                  : (job.result_names?.[0] || "").endsWith(".pptx")
                  ? async () => {
                      clearPreviews();
                      setPreviewError("");
                      setPreviewLoading(true);
                      try {
                        const prev = await previewJobStructured<PptxPreviewResult>(job.id);
                        setPptxPreview(prev);
                      } catch (err: any) {
                        setPreviewError(err?.message || "Could not load PowerPoint preview.");
                      } finally {
                        setPreviewLoading(false);
                      }
                    }
                  : (job.result_types?.[0] || "").startsWith("image/")
                  ? () => setImagePreviewOpen((v) => !v)
                  : undefined
              }
              onProcessAnother={resetToolState}
              onBackToTools={() => {
                resetToolState();
                setSelectedTool(null);
              }}
            >
              {previewLoading && (
                <div className="space-y-3 rounded-xl border border-[#d6e5f5] bg-[#f4f8fd] p-5 dark:border-[#0d4073] dark:bg-slate-900/80" role="status" aria-live="polite">
                  <div className="flex items-center gap-2.5 text-xs font-semibold text-[#0463c2] dark:text-sky-300">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Rendering preview… preparing pages, tables &amp; embedded diagrams
                  </div>
                  <div className="space-y-2 animate-pulse">
                    <div className="h-3.5 w-2/5 rounded bg-[#d6e5f5] dark:bg-slate-700" />
                    <div className="h-3 w-full rounded bg-slate-200 dark:bg-slate-800" />
                    <div className="h-3 w-11/12 rounded bg-slate-200 dark:bg-slate-800" />
                    <div className="h-3 w-4/5 rounded bg-slate-200 dark:bg-slate-800" />
                    <div className="h-32 w-full rounded-lg bg-slate-200/80 dark:bg-slate-800/80" />
                  </div>
                </div>
              )}
              {previewError && (
                <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-medium text-red-700 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-300">
                  {previewError}
                </div>
              )}
              {previewResultUrl && (
                <iframe src={previewResultUrl} title="Output Preview" className="h-96 w-full rounded-xl border border-slate-200" />
              )}
              {xlsxPreview && (
                <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950">
                  <div className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                    Excel Workbook Preview ({xlsxPreview.sheet_count} sheet{xlsxPreview.sheet_count === 1 ? "" : "s"})
                  </div>
                  {xlsxPreview.sheets.map((sh) => (
                    <div key={sh.title} className="space-y-1.5">
                      <span className="text-[11px] font-bold uppercase text-slate-500">{sh.title}</span>
                      <div className="max-h-60 overflow-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
                        <table className="w-full border-collapse text-left text-[11px]">
                          <tbody>
                            {sh.rows.map((row, ri) => (
                              <tr key={ri} className={ri === 0 ? "bg-slate-100 font-semibold dark:bg-slate-800" : "border-t border-slate-100 dark:border-slate-800"}>
                                {row.map((cell, ci) => (
                                  <td key={ci} className="border-r border-slate-100 px-2 py-1 dark:border-slate-800">{cell}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {pptxPreview && (
                <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950">
                  <div className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                    PowerPoint Slide Preview ({pptxPreview.slide_count} slides)
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {pptxPreview.slides.map((sl) => (
                      <div key={sl.slide} className="space-y-2 rounded-xl border border-slate-200 bg-white p-3 text-xs dark:border-slate-800 dark:bg-slate-900">
                        <div className="flex items-center justify-between font-semibold text-slate-500">
                          <span>Slide {sl.slide}</span>
                          {sl.table_count > 0 && <span>{sl.table_count} table(s)</span>}
                        </div>
                        {sl.image && <img src={sl.image} alt={`Slide ${sl.slide}`} className="max-h-40 w-full rounded border object-contain" />}
                        {sl.texts.slice(0, 4).map((t, idx) => (
                          <p key={idx} className="line-clamp-2 text-[11px] text-slate-700 dark:text-slate-300">{t}</p>
                        ))}
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {imagePreviewOpen && job.item_urls && (
                <div className="grid gap-3 sm:grid-cols-3">
                  {job.item_urls.slice(0, 12).map((u, idx) => (
                    <img key={idx} src={u} alt={job.result_names[idx] || `Image ${idx + 1}`} className="w-full rounded-xl border border-slate-200 bg-white object-contain" />
                  ))}
                </div>
              )}
              {docxPreview && (
                <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                    <span className="font-semibold text-slate-700 dark:text-slate-200">Converted Word (DOCX) Preview</span>
                    <span>
                      {docxPreview.paragraph_count} paragraphs · {docxPreview.table_count} tables · {docxPreview.image_count} embedded figures
                    </span>
                  </div>
                  <div
                    className="prose prose-sm max-h-[560px] max-w-none overflow-y-auto rounded-lg border border-slate-200 bg-white p-5 text-slate-900 shadow-inner [&_h1]:text-lg [&_h1]:font-bold [&_h2]:text-base [&_h2]:font-bold [&_h3]:text-sm [&_h3]:font-bold [&_p]:my-1.5 [&_table]:my-3 [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-slate-300 [&_td]:p-2 [&_td]:align-top"
                    dangerouslySetInnerHTML={{ __html: docxPreview.html }}
                  />
                </div>
              )}
            </ResultPanel>
          )}
          {phase === "error" && (
            <ErrorPanel
              message={errorMsg}
              onRetry={handleProcess}
              onBack={() => {
                resetToolState();
                setSelectedTool(null);
              }}
            />
          )}
        </>
      }
    />
  );
};
