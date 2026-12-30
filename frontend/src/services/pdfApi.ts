import { humanizeApiError, uploadFormWithProgress } from "./apiClient";

export interface PdfInspectResult {
  page_count?: number;
  encrypted?: boolean;
  is_scanned_likely?: boolean;
  selectable_chars?: number;
  page_sizes?: Array<{ width: number; height: number }>;
  thumbnails?: string[];
  file_type?: string;
  sheets?: Array<{ title: string; preview: string[][] }>;
  slide_count?: number;
  paragraph_count?: number;
  table_count?: number;
}

export interface PdfPageRender {
  page: number;
  page_count: number;
  width: number;
  height: number;
  image: string;
}

export interface PdfJobStatus {
  id: string;
  tool: string;
  status: "queued" | "processing" | "completed" | "failed";
  progress: number;
  error?: string | null;
  original_bytes: number;
  result_bytes: number;
  result_count: number;
  result_names: string[];
  result_types: string[];
  result_sizes: number[];
  download_url: string | null;
  item_urls: string[];
  metadata?: Record<string, any>;
}

export interface EditPreviewResult {
  page: number;
  page_count: number;
  width: number;
  height: number;
  edited_image: string;
  original_image: string | null;
  source_page: number;
}

export interface DocxPreviewResult {
  paragraph_count: number;
  table_count: number;
  image_count: number;
  html: string;
}

export interface XlsxPreviewResult {
  sheet_count: number;
  sheets: Array<{ title: string; rows: string[][] }>;
}

export interface PptxPreviewResult {
  slide_count: number;
  slides: Array<{ slide: number; texts: string[]; table_count: number; image: string | null }>;
}

export interface UniversalPreviewResult {
  type?:
    | "pdf"
    | "pdf_iframe"
    | "pdf_encrypted"
    | "docx"
    | "xlsx"
    | "pptx"
    | "image"
    | "image_set"
    | "zip"
    | "text"
    | "json";
  // PDF / encrypted PDF
  page?: number;
  page_count?: number;
  width?: number;
  height?: number;
  image?: string;
  encrypted?: boolean;
  needs_password?: boolean;
  wrong_password?: boolean;
  message?: string;
  // DOCX
  paragraph_count?: number;
  table_count?: number;
  image_count?: number;
  html?: string;
  // XLSX
  sheet_count?: number;
  sheets?: Array<{ title: string; rows: string[][] }>;
  // PPTX
  slide_count?: number;
  slides?: Array<{ slide: number; texts: string[]; table_count: number; image: string | null }>;
  // Image / ZIP
  filename?: string;
  total_items?: number;
  truncated?: boolean;
  entries?: Array<{ name: string; size_bytes: number; is_image: boolean }>;
  images?: Array<{ name: string; data_uri: string }>;
  // Text / JSON
  content?: string;
  total_chars?: number;
}

export async function fetchResultPreview(
  previewUrl: string,
  options: { index?: number; page?: number; dpi?: number; password?: string } = {}
): Promise<UniversalPreviewResult> {
  const url = new URL(previewUrl, window.location.origin);
  if (options.index !== undefined) url.searchParams.set("index", String(options.index));
  if (options.page !== undefined) url.searchParams.set("page", String(options.page));
  if (options.dpi !== undefined) url.searchParams.set("dpi", String(options.dpi));
  if (options.password) url.searchParams.set("password", options.password);
  const res = await fetch(url.toString());
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body as UniversalPreviewResult;
}

export interface MonitorEvent {
  id: string;
  timestamp: string;
  category: string;
  action: string;
  status: string;
  duration_ms?: number;
  input_bytes?: number;
  output_bytes?: number;
  http_status?: number;
  client_ip?: string;
  correlation_id?: string;
  detail?: string;
  metadata?: Record<string, any>;
}

export interface MonitorSummary {
  total_events: number;
  failed_events: number;
  denied_events: number;
  success_rate: number;
  avg_duration_ms: number;
  by_category: Record<string, number>;
  by_status: Record<string, number>;
  top_actions: Array<{ action: string; count: number }>;
  logs_dir: string;
  total_log_bytes: number;
  log_files: Array<{ name: string; size_bytes: number }>;
  vault_encrypted: boolean;
}

export async function inspectFile(file: File, dpi = 96): Promise<PdfInspectResult> {
  const form = new FormData();
  form.append("file", file);
  form.append("dpi", String(dpi));
  const res = await fetch("/api/v1/tools/inspect", { method: "POST", body: form });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function renderPdfPage(file: File, page: number, dpi = 150): Promise<PdfPageRender> {
  const form = new FormData();
  form.append("file", file);
  form.append("page", String(page));
  form.append("dpi", String(dpi));
  const res = await fetch("/api/v1/tools/render-page", { method: "POST", body: form });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function runPdfJob(
  toolId: string,
  form: FormData,
  callbacks: {
    onUploadProgress?: (pct: number) => void;
    onBackendProgress?: (pct: number) => void;
    isCancelled?: () => boolean;
  } = {}
): Promise<PdfJobStatus> {
  const job = await uploadFormWithProgress<{ id: string }>(
    `/api/v1/tools/${toolId}/jobs`,
    form,
    { authenticated: false, onUploadProgress: callbacks.onUploadProgress }
  );

  let delay = 350;
  for (let i = 0; i < 160; i++) {
    if (callbacks.isCancelled?.()) {
      throw new Error("CANCELLED");
    }
    const pollRes = await fetch(`/api/v1/jobs/${job.id}`);
    const status: PdfJobStatus = await pollRes.json();
    if (!pollRes.ok) {
      throw new Error(humanizeApiError((status as any).detail, pollRes.status));
    }
    callbacks.onBackendProgress?.(status.progress ?? 0);
    if (status.status === "completed") return status;
    if (status.status === "failed") {
      throw new Error(status.error || "Document processing failed.");
    }
    await new Promise((r) => setTimeout(r, delay));
    delay = Math.min(delay + 120, 1200);
  }
  throw new Error("Processing timed out. Please retry with a smaller document.");
}

export async function fetchResultAsFile(url: string, filename: string, mimeType = "application/pdf"): Promise<File> {
  const res = await fetch(url);
  if (!res.ok) throw new Error("Could not load generated output file");
  const blob = await res.blob();
  return new File([blob], filename, { type: mimeType });
}

export async function previewEditPage(
  file: File,
  actions: any[],
  page: number,
  options: { dpi?: number; pageOrder?: number[]; rotations?: Record<string, number> } = {}
): Promise<EditPreviewResult> {
  const form = new FormData();
  form.append("file", file);
  form.append("page", String(page));
  form.append("dpi", String(options.dpi ?? 150));
  form.append("actions", JSON.stringify(actions));
  if (options.pageOrder) form.append("page_order", options.pageOrder.join(","));
  if (options.rotations) form.append("rotations", JSON.stringify(options.rotations));
  const res = await fetch("/api/v1/tools/edit/preview", { method: "POST", body: form });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function previewJobDocx(jobId: string): Promise<DocxPreviewResult> {
  const res = await fetch(`/api/v1/jobs/${jobId}/preview`);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function previewJobStructured<T = any>(jobId: string): Promise<T> {
  const res = await fetch(`/api/v1/jobs/${jobId}/preview`);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body as T;
}

export async function unlockMonitor(password: string): Promise<{ token: string; expires_at: number }> {
  const res = await fetch("/api/v1/monitor/unlock", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function fetchMonitorSummary(token: string): Promise<MonitorSummary> {
  const res = await fetch("/api/v1/monitor/summary", {
    headers: { "X-Monitor-Token": token },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function fetchMonitorLogs(
  token: string,
  params: { category?: string; status?: string; search?: string; limit?: number } = {}
): Promise<MonitorEvent[]> {
  const qs = new URLSearchParams();
  if (params.category && params.category !== "all") qs.set("category", params.category);
  if (params.status && params.status !== "all") qs.set("status", params.status);
  if (params.search?.trim()) qs.set("search", params.search.trim());
  qs.set("limit", String(params.limit ?? 200));
  const res = await fetch(`/api/v1/monitor/logs?${qs.toString()}`, {
    headers: { "X-Monitor-Token": token },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body.events || [];
}

export async function downloadMonitorExport(token: string, vaultOnly = false): Promise<Blob> {
  const res = await fetch(`/api/v1/monitor/export?vault_only=${vaultOnly}`, {
    headers: { "X-Monitor-Token": token },
  });
  if (!res.ok) throw new Error("Failed to export monitor logs");
  return res.blob();
}

export interface BatchItemStatus {
  task_id: string;
  filename: string;
  size_bytes: number;
  status: "queued" | "processing" | "completed" | "failed" | "cancelled";
  progress: number;
  error?: string | null;
  result_names: string[];
  result_types: string[];
  result_sizes: number[];
  download_url?: string | null;
  item_urls: string[];
  preview_url?: string | null;
  metadata?: Record<string, any>;
  duration_ms: number;
  attempts: number;
}

export interface BatchStatus {
  batch_id: string;
  tool: string;
  tenant_id: string;
  status: "queued" | "processing" | "completed" | "partial" | "failed" | "cancelled";
  progress: number;
  total_files: number;
  completed_files: number;
  failed_files: number;
  cancelled_files: number;
  processing_files: number;
  queued_files: number;
  total_bytes: number;
  output_bytes: number;
  created_at: string | number;
  expires_at: string | number;
  zip_download_url?: string | null;
  report_download_url?: string | null;
  items: BatchItemStatus[];
}

export interface QueueMetrics {
  queues: Array<{
    name: string;
    concurrency_limit: number;
    active: number;
  }>;
  limits: {
    max_upload_bytes: number;
    max_batch_files: number;
    max_batch_bytes: number;
    max_pdf_pages: number;
    chunk_size_bytes: number;
    task_timeout_seconds: number;
    batch_ttl_seconds: number;
  };
}

export async function getOrchestratorQueues(): Promise<QueueMetrics> {
  const res = await fetch("/api/v1/orchestrator/queues");
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function uploadFileChunked(
  tool: string,
  file: File,
  chunkSizeBytes = 2 * 1024 * 1024,
  onProgress?: (pct: number) => void
): Promise<{ staged_key: string; filename: string; size_bytes: number }> {
  const totalChunks = Math.max(1, Math.ceil(file.size / chunkSizeBytes));
  const initRes = await fetch("/api/v1/uploads/chunks/init", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      tool,
      filename: file.name,
      total_size: file.size,
      total_chunks: totalChunks,
    }),
  });
  const initBody = await initRes.json().catch(() => ({}));
  if (!initRes.ok) throw new Error(humanizeApiError(initBody.detail, initRes.status));
  const uploadId: string = initBody.upload_id;
  const serverChunkSize: number = initBody.chunk_size_bytes || chunkSizeBytes;

  for (let idx = 0; idx < totalChunks; idx++) {
    const start = idx * serverChunkSize;
    const end = Math.min(file.size, start + serverChunkSize);
    const slice = file.slice(start, end);
    const form = new FormData();
    form.append("chunk", slice, `${file.name}.part${idx}`);
    const putRes = await fetch(`/api/v1/uploads/chunks/${uploadId}/${idx}`, {
      method: "PUT",
      body: form,
    });
    const putBody = await putRes.json().catch(() => ({}));
    if (!putRes.ok) throw new Error(humanizeApiError(putBody.detail, putRes.status));
    onProgress?.(Math.round(((idx + 1) / totalChunks) * 100));
  }

  const doneRes = await fetch(`/api/v1/uploads/chunks/${uploadId}/complete`, { method: "POST" });
  const doneBody = await doneRes.json().catch(() => ({}));
  if (!doneRes.ok) throw new Error(humanizeApiError(doneBody.detail, doneRes.status));
  return doneBody;
}

export async function createBatch(form: FormData): Promise<BatchStatus> {
  const res = await fetch("/api/v1/batches", { method: "POST", body: form });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function getBatch(batchId: string): Promise<BatchStatus> {
  const res = await fetch(`/api/v1/batches/${encodeURIComponent(batchId)}`);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function retryBatch(batchId: string, taskId?: string): Promise<BatchStatus> {
  const qs = taskId ? `?task_id=${encodeURIComponent(taskId)}` : "";
  const res = await fetch(`/api/v1/batches/${encodeURIComponent(batchId)}/retry${qs}`, {
    method: "POST",
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function cancelBatch(batchId: string, taskId?: string): Promise<BatchStatus> {
  const qs = taskId ? `?task_id=${encodeURIComponent(taskId)}` : "";
  const res = await fetch(`/api/v1/batches/${encodeURIComponent(batchId)}/cancel${qs}`, {
    method: "POST",
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function previewBatchItemDocx(previewUrl: string): Promise<DocxPreviewResult> {
  const res = await fetch(previewUrl);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body;
}

export async function previewBatchItemStructured<T = Record<string, unknown>>(previewUrl: string): Promise<T> {
  const res = await fetch(previewUrl);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(humanizeApiError(body.detail, res.status));
  return body as T;
}
