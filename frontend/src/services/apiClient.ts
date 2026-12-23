import type { AIJobResponse, AskTurn } from "../types/ai";

// Strictly in-memory token store (never localStorage or sessionStorage)
let inMemoryToken: string | null = null;
let inMemoryCorrelationId = "";

export function setAccessToken(token: string | null, correlationId = ""): void {
  inMemoryToken = token;
  if (correlationId) inMemoryCorrelationId = correlationId;
}

export function getAccessToken(): string | null {
  return inMemoryToken;
}

export function clearAccessToken(): void {
  inMemoryToken = null;
  inMemoryCorrelationId = "";
}

export async function ensureToken(): Promise<string> {
  if (inMemoryToken) return inMemoryToken;
  // In standalone local development mode, request a short-lived dev token
  const res = await fetch("/api/v1/ai/dev-token", { method: "POST" });
  if (!res.ok) {
    throw new Error("Missing FMS access token. Please open this workspace through VAPS FMS.");
  }
  const data = await res.json();
  inMemoryToken = data.access_token;
  return data.access_token;
}

async function authHeaders(): Promise<Record<string, string>> {
  const token = await ensureToken();
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
  };
  if (inMemoryCorrelationId) {
    headers["X-Correlation-ID"] = inMemoryCorrelationId;
  }
  return headers;
}

export async function postForm<T = Record<string, any>>(
  url: string,
  formData: FormData
): Promise<AIJobResponse<T>> {
  const headers = await authHeaders();
  const res = await fetch(url, {
    method: "POST",
    headers,
    body: formData,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(humanizeApiError(body.detail, res.status));
  }
  return body;
}

export async function uploadFormWithProgress<T = Record<string, any>>(
  url: string,
  formData: FormData,
  options: {
    authenticated?: boolean;
    onUploadProgress?: (percent: number) => void;
  } = {}
): Promise<T> {
  const { authenticated = true, onUploadProgress } = options;
  const headers = authenticated ? await authHeaders() : {};

  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    Object.entries(headers).forEach(([k, v]) => xhr.setRequestHeader(k, v));

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable && onUploadProgress) {
        onUploadProgress(Math.round((evt.loaded / evt.total) * 100));
      }
    };

    xhr.onload = () => {
      let body: any = {};
      try {
        body = JSON.parse(xhr.responseText || "{}");
      } catch {
        body = {};
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(body as T);
      } else {
        reject(new Error(humanizeApiError(body.detail, xhr.status)));
      }
    };

    xhr.onerror = () => reject(new Error("Network error while uploading document. Please check your connection and retry."));
    xhr.ontimeout = () => reject(new Error("Request timed out while processing the document."));
    xhr.send(formData);
  });
}

export function humanizeApiError(detail: string | undefined, status: number): string {
  if (status === 413) return "The uploaded file exceeds the maximum allowed size limit.";
  if (status === 401) return "Your session token is missing or expired. Please reload from VAPS FMS.";
  if (status === 403) return detail || "You do not have permission to use this feature.";
  if (status === 429) return detail || "Too many concurrent requests. Please wait a few seconds and try again.";
  if (detail && !detail.includes("Traceback")) return detail;
  if (status >= 500) return "The document could not be processed on the server. Please verify the file is valid and try again.";
  return `Request failed (${status})`;
}

export async function postJson<T = Record<string, any>>(
  url: string,
  payload: unknown
): Promise<T> {
  const headers = await authHeaders();
  const res = await fetch(url, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(body.detail || `Request failed (${res.status})`);
  }
  return body;
}

export async function pollJob<T = Record<string, any>>(
  jobId: string,
  onProgress?: (progress: number) => void
): Promise<AIJobResponse<T>> {
  const headers = await authHeaders();
  for (let i = 0; i < 120; i++) {
    const res = await fetch(`/api/v1/ai/jobs/${jobId}`, { headers });
    const data: AIJobResponse<T> = await res.json();
    if (!res.ok) throw new Error((data as any).detail || "Failed to fetch job status");
    onProgress?.(data.progress);
    if (data.status === "completed") return data;
    if (data.status === "failed" || data.status === "cancelled") {
      throw new Error(data.error || `Job ${data.status}`);
    }
    await new Promise((r) => setTimeout(r, 800));
  }
  throw new Error("Processing timed out");
}

export async function downloadAuthorizedFile(downloadUrl: string, filename: string): Promise<void> {
  const headers = await authHeaders();
  const res = await fetch(downloadUrl, { headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Download expired or unauthorized");
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function askQuery(
  jobId: string,
  question: string,
  history: AskTurn[]
): Promise<{ answer: string; citations: Array<{ filename: string; page: number; quote: string }>; provider?: string }> {
  return postJson("/api/v1/ask/query", {
    job_id: jobId,
    question,
    history: history.map((h) => ({ role: h.role, content: h.content })),
  });
}
