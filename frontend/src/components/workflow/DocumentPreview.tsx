import React, { useEffect, useState } from "react";
import { Eye, FileText } from "lucide-react";

interface DocumentPreviewProps {
  files: File[];
}

export const DocumentPreview: React.FC<DocumentPreviewProps> = ({ files }) => {
  const [previews, setPreviews] = useState<Array<{ name: string; type: string; url: string }>>([]);

  useEffect(() => {
    const created = files.slice(0, 3).map((f) => ({
      name: f.name,
      type: f.type,
      url: URL.createObjectURL(f),
    }));
    setPreviews(created);
    return () => {
      created.forEach((p) => URL.revokeObjectURL(p.url));
    };
  }, [files]);

  if (!previews.length) return null;

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
        <Eye className="h-3.5 w-3.5" /> Document Preview
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        {previews.map((p, idx) => {
          const isPdf = p.type === "application/pdf" || p.name.toLowerCase().endsWith(".pdf");
          const isImage = p.type.startsWith("image/");
          return (
            <div
              key={`${p.name}-${idx}`}
              className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900"
            >
              {isPdf ? (
                <iframe
                  src={`${p.url}#toolbar=0&navpanes=0`}
                  title={p.name}
                  className="h-52 w-full bg-white"
                />
              ) : isImage ? (
                <img src={p.url} alt={p.name} className="h-52 w-full object-contain bg-white dark:bg-slate-950" />
              ) : (
                <div className="flex h-36 flex-col items-center justify-center gap-2 p-4 text-center text-xs text-slate-500">
                  <FileText className="h-8 w-8 text-blue-500" />
                  <span className="max-w-full truncate font-medium text-slate-700 dark:text-slate-300">
                    {p.name}
                  </span>
                  <span>Office document ready for server-side processing</span>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
