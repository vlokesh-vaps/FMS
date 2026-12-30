import React, { useEffect, useState } from "react";
import { FileArchive, FileCode2, FileText, Loader2, Lock } from "lucide-react";
import {
  fetchResultPreview,
  type UniversalPreviewResult,
} from "../../services/pdfApi";
import { formatBytes } from "./FileList";

export interface PreviewTarget {
  /** Base preview API URL, e.g. `/api/v1/jobs/{id}/preview` or batch `preview_url` */
  previewUrl: string;
  /** Optional direct file URL for native browser PDF iframe rendering */
  downloadUrl?: string | null;
  /** Result filename(s) for format detection and multi-file tabs */
  resultNames?: string[];
  /** Result MIME type(s) */
  resultTypes?: string[];
  /** Optional per-file URLs (for split / image sets) */
  itemUrls?: string[];
  /** Set true when the output PDF is known to be password-protected */
  isEncryptedPdf?: boolean;
}

interface OutputPreviewPanelProps {
  target: PreviewTarget | null;
  loading?: boolean;
  onLoadingChange?: (loading: boolean) => void;
  title?: string;
}

export const OutputPreviewPanel: React.FC<OutputPreviewPanelProps> = ({
  target,
  onLoadingChange,
  title = "Output Preview",
}) => {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [pdfIframeUrl, setPdfIframeUrl] = useState<string | null>(null);
  const [data, setData] = useState<UniversalPreviewResult | null>(null);
  const [password, setPassword] = useState("");
  const [pageNum, setPageNum] = useState(1);

  const setBusy = (val: boolean) => {
    setLoading(val);
    onLoadingChange?.(val);
  };

  useEffect(() => {
    setActiveIndex(0);
    setPageNum(1);
    setPassword("");
  }, [target?.previewUrl]);

  useEffect(() => {
    if (!target) {
      setPdfIframeUrl(null);
      setData(null);
      setError("");
      return;
    }

    let cancelled = false;

    const load = async () => {
      setError("");
      setData(null);
      setPdfIframeUrl(null);
      setBusy(true);
      try {
        const names = target.resultNames || [];
        const types = target.resultTypes || [];
        const activeName = (names[activeIndex] || names[0] || "").toLowerCase();
        const activeType = (types[activeIndex] || types[0] || "").toLowerCase();
        const itemUrls = target.itemUrls || [];
        const isImageSet = itemUrls.length > 1 && activeType.startsWith("image/");

        if (isImageSet) {
          setData({
            type: "image_set",
            images: itemUrls.slice(0, 24).map((url, idx) => ({
              name: names[idx] || `Image ${idx + 1}`,
              data_uri: url,
            })),
          });
          return;
        }

        const isPdf = activeName.endsWith(".pdf") || activeType === "application/pdf";
        if (isPdf && !target.isEncryptedPdf) {
          const directUrl = itemUrls[activeIndex] || target.downloadUrl;
          if (directUrl) {
            // Point the iframe to the HTTP inline endpoint so the browser's built-in
            // PDF viewer uses the real document filename instead of a random blob UUID.
            const inlineUrl = new URL(directUrl, window.location.origin);
            inlineUrl.searchParams.set("inline", "1");
            const finalUrl = `${inlineUrl.pathname}${inlineUrl.search}`;
            if (!cancelled) {
              setPdfIframeUrl(finalUrl);
              setData({ type: "pdf_iframe" });
            }
            return;
          }
        }

        const prev = await fetchResultPreview(target.previewUrl, {
          index: activeIndex,
          page: pageNum,
        });
        if (!cancelled) setData(prev);
      } catch (err: any) {
        if (!cancelled) setError(err?.message || "Could not load preview.");
      } finally {
        if (!cancelled) setBusy(false);
      }
    };

    void load();
    return () => {
      cancelled = true;
    };
  }, [target, activeIndex]);

  const handleUnlockPdf = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target || !password.trim()) return;
    setError("");
    setBusy(true);
    try {
      const prev = await fetchResultPreview(target.previewUrl, {
        index: activeIndex,
        page: 1,
        password,
      });
      setPageNum(1);
      setData(prev);
    } catch (err: any) {
      setError(err?.message || "Could not unlock PDF preview.");
    } finally {
      setBusy(false);
    }
  };

  const handleEncryptedPageChange = async (nextPage: number) => {
    if (!target) return;
    setBusy(true);
    setError("");
    try {
      const prev = await fetchResultPreview(target.previewUrl, {
        index: activeIndex,
        page: nextPage,
        password: password || undefined,
      });
      setPageNum(nextPage);
      setData(prev);
    } catch (err: any) {
      setError(err?.message || "Could not load page.");
    } finally {
      setBusy(false);
    }
  };

  if (!target) return null;

  const resultNames = target.resultNames || [];
  const showMultiTabs =
    resultNames.length > 1 &&
    !((target.resultTypes?.[0] || "").toLowerCase().startsWith("image/"));

  return (
    <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">{title}</span>
        {showMultiTabs && (
          <div className="flex flex-wrap items-center gap-1.5">
            {resultNames.slice(0, 24).map((name, idx) => (
              <button
                key={`${name}-${idx}`}
                type="button"
                onClick={() => setActiveIndex(idx)}
                className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                  idx === activeIndex
                    ? "border-[#0463c2] bg-[#0463c2] text-white"
                    : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
                }`}
              >
                {name}
              </button>
            ))}
          </div>
        )}
      </div>

      {loading && (
        <div
          className="space-y-3 rounded-xl border border-[#d6e5f5] bg-[#f4f8fd] p-5 dark:border-[#0d4073] dark:bg-slate-900/80"
          role="status"
          aria-live="polite"
        >
          <div className="flex items-center gap-2.5 text-xs font-semibold text-[#0463c2] dark:text-sky-300">
            <Loader2 className="h-4 w-4 animate-spin" />
            Rendering preview…
          </div>
          <div className="space-y-2 animate-pulse">
            <div className="h-3.5 w-2/5 rounded bg-[#d6e5f5] dark:bg-slate-700" />
            <div className="h-3 w-full rounded bg-slate-200 dark:bg-slate-800" />
            <div className="h-28 w-full rounded-lg bg-slate-200/80 dark:bg-slate-800/80" />
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-medium text-red-700 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-300">
          {error}
        </div>
      )}

      {!loading && data?.type === "pdf_iframe" && pdfIframeUrl && (
        <div className="space-y-2">
          <iframe
            src={pdfIframeUrl}
            title={resultNames[activeIndex] || "PDF Output Preview"}
            className="h-[460px] w-full rounded-xl border border-slate-200 bg-white dark:border-slate-800"
          />
          <div className="flex justify-end">
            <a
              href={pdfIframeUrl}
              target="_blank"
              rel="noreferrer"
              className="text-[11px] font-semibold text-[#0463c2] hover:underline dark:text-sky-300"
            >
              Open PDF in new tab
            </a>
          </div>
        </div>
      )}

      {!loading && data?.type === "pdf_encrypted" && (
        <form
          onSubmit={handleUnlockPdf}
          className="space-y-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 dark:border-amber-900/60 dark:bg-amber-950/30"
        >
          <div className="flex items-start gap-2.5 text-xs text-amber-900 dark:text-amber-200">
            <Lock className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <div>
              <p className="font-semibold">Password-protected PDF</p>
              <p className="mt-0.5 text-amber-700 dark:text-amber-300">{data.message}</p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter PDF password to preview"
              className="flex-1 min-w-[200px] rounded-lg border border-amber-300 bg-white px-3 py-1.5 text-xs text-slate-900 outline-none focus:border-[#0463c2] dark:border-amber-800 dark:bg-slate-900 dark:text-slate-100"
            />
            <button
              type="submit"
              className="rounded-lg bg-[#0463c2] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#0d4073]"
            >
              Unlock Preview
            </button>
          </div>
        </form>
      )}

      {!loading && data?.type === "pdf" && data.image && (
        <div className="space-y-2">
          {data.page_count && data.page_count > 1 && (
            <div className="flex items-center justify-between text-xs text-slate-500">
              <span>
                Page {data.page || pageNum} of {data.page_count}
              </span>
              <div className="flex gap-1.5">
                <button
                  type="button"
                  disabled={(data.page || pageNum) <= 1}
                  onClick={() => handleEncryptedPageChange((data.page || pageNum) - 1)}
                  className="rounded border border-slate-200 bg-white px-2 py-0.5 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900"
                >
                  Prev
                </button>
                <button
                  type="button"
                  disabled={(data.page || pageNum) >= data.page_count}
                  onClick={() => handleEncryptedPageChange((data.page || pageNum) + 1)}
                  className="rounded border border-slate-200 bg-white px-2 py-0.5 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900"
                >
                  Next
                </button>
              </div>
            </div>
          )}
          <img
            src={data.image}
            alt={`PDF Page ${data.page || pageNum}`}
            className="mx-auto max-h-[540px] rounded-xl border border-slate-200 bg-white object-contain"
          />
        </div>
      )}

      {!loading && data?.type === "docx" && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
            <span className="font-semibold text-slate-700 dark:text-slate-200">Converted Word (DOCX) Preview</span>
            <span>
              {data.paragraph_count} paragraphs · {data.table_count} tables · {data.image_count} embedded figures
            </span>
          </div>
          <div
            className="prose prose-sm max-h-[560px] max-w-none overflow-y-auto rounded-lg border border-slate-200 bg-white p-5 text-slate-900 shadow-inner [&_h1]:text-lg [&_h1]:font-bold [&_h2]:text-base [&_h2]:font-bold [&_h3]:text-sm [&_h3]:font-bold [&_p]:my-1.5 [&_table]:my-3 [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-slate-300 [&_td]:p-2 [&_td]:align-top"
            dangerouslySetInnerHTML={{ __html: data.html || "" }}
          />
        </div>
      )}

      {!loading && data?.type === "xlsx" && data.sheets && (
        <div className="space-y-3">
          <div className="text-xs font-semibold text-slate-700 dark:text-slate-200">
            Excel Workbook Preview ({data.sheet_count} sheet{data.sheet_count === 1 ? "" : "s"})
          </div>
          {data.sheets.map((sh) => (
            <div key={sh.title} className="space-y-1.5">
              <span className="text-[11px] font-bold uppercase text-slate-500">{sh.title}</span>
              {sh.rows.length === 0 ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-3 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
                  No table rows or selectable text found in this sheet. If this PDF is scanned, enable <strong>OCR (Scanned)</strong> mode and convert again.
                </div>
              ) : (
                <div className="max-h-60 overflow-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
                  <table className="w-full border-collapse text-left text-[11px]">
                    <tbody>
                      {sh.rows.map((row, ri) => (
                        <tr
                          key={ri}
                          className={
                            ri === 0
                              ? "bg-slate-100 font-semibold dark:bg-slate-800"
                              : "border-t border-slate-100 dark:border-slate-800"
                          }
                        >
                          {row.map((cell, ci) => (
                            <td key={ci} className="border-r border-slate-100 px-2 py-1 dark:border-slate-800">
                              {cell}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {!loading && data?.type === "pptx" && data.slides && (
        <div className="space-y-3">
          <div className="text-xs font-semibold text-slate-700 dark:text-slate-200">
            PowerPoint Slide Preview ({data.slide_count} slides)
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {data.slides.map((sl) => (
              <div
                key={sl.slide}
                className="space-y-2 rounded-xl border border-slate-200 bg-white p-3 text-xs dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-center justify-between font-semibold text-slate-500">
                  <span>Slide {sl.slide}</span>
                  {sl.table_count > 0 && <span>{sl.table_count} table(s)</span>}
                </div>
                {sl.image && (
                  <img src={sl.image} alt={`Slide ${sl.slide}`} className="max-h-40 w-full rounded border object-contain" />
                )}
                {sl.texts.slice(0, 4).map((t, idx) => (
                  <p key={idx} className="line-clamp-2 text-[11px] text-slate-700 dark:text-slate-300">
                    {t}
                  </p>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}

      {!loading && data?.type === "image" && data.image && (
        <div className="space-y-2 text-center">
          <img
            src={data.image}
            alt={data.filename || "Output image"}
            className="mx-auto max-h-[500px] rounded-xl border border-slate-200 bg-white object-contain"
          />
          {data.width && data.height ? (
            <p className="text-[11px] text-slate-500">
              {data.filename} · {data.width} × {data.height}px
            </p>
          ) : null}
        </div>
      )}

      {!loading && data?.type === "image_set" && data.images && (
        <div className="grid gap-3 sm:grid-cols-3">
          {data.images.map((im, idx) => (
            <div key={idx} className="space-y-1 rounded-xl border border-slate-200 bg-white p-2 dark:border-slate-800 dark:bg-slate-900">
              <img src={im.data_uri} alt={im.name} className="h-44 w-full rounded object-contain" />
              <p className="truncate text-center text-[11px] text-slate-500">{im.name}</p>
            </div>
          ))}
        </div>
      )}

      {!loading && data?.type === "zip" && (
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-700 dark:text-slate-200">
            <FileArchive className="h-4 w-4 text-[#0463c2]" />
            Archive Contents ({data.total_items} file{data.total_items === 1 ? "" : "s"}
            {data.truncated ? `, showing first ${data.entries?.length || 0}` : ""})
          </div>
          {data.images && data.images.length > 0 && (
            <div className="grid gap-3 sm:grid-cols-3">
              {data.images.map((im, idx) => (
                <div key={idx} className="space-y-1 rounded-xl border border-slate-200 bg-white p-2 dark:border-slate-800 dark:bg-slate-900">
                  <img src={im.data_uri} alt={im.name} className="h-36 w-full rounded object-contain" />
                  <p className="truncate text-center text-[11px] text-slate-500">{im.name}</p>
                </div>
              ))}
            </div>
          )}
          {data.entries && data.entries.length > 0 && (
            <div className="max-h-48 overflow-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
              <ul className="divide-y divide-slate-100 text-xs dark:divide-slate-800">
                {data.entries.map((entry, idx) => (
                  <li key={idx} className="flex items-center justify-between px-3 py-1.5">
                    <span className="truncate text-slate-700 dark:text-slate-200">{entry.name}</span>
                    <span className="ml-2 shrink-0 text-[11px] text-slate-400">{formatBytes(entry.size_bytes)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {!loading && (data?.type === "text" || data?.type === "json") && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span className="inline-flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-200">
              {data.type === "json" ? (
                <FileCode2 className="h-4 w-4 text-[#0463c2]" />
              ) : (
                <FileText className="h-4 w-4 text-[#0463c2]" />
              )}
              {data.type === "json" ? "JSON Metadata Preview" : "Extracted Text Preview"}
            </span>
            <span>
              {(data.total_chars || 0).toLocaleString()} chars{data.truncated ? " (truncated)" : ""}
            </span>
          </div>
          <pre className="max-h-[460px] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-slate-200 bg-white p-4 font-mono text-[11px] leading-relaxed text-slate-800 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100">
            {data.content || "(empty)"}
          </pre>
        </div>
      )}
    </div>
  );
};
