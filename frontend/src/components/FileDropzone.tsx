import React, { useRef, useState } from "react";
import { FileText, Upload, X } from "lucide-react";

interface FileDropzoneProps {
  accept?: string;
  multiple?: boolean;
  files: File[];
  onFilesChange: (files: File[]) => void;
  label?: string;
  hint?: string;
}

export const FileDropzone: React.FC<FileDropzoneProps> = ({
  accept = ".pdf,.docx,.png,.jpg,.jpeg,.tiff",
  multiple = false,
  files,
  onFilesChange,
  label = "Drop document(s) here or click to browse",
  hint = "PDF, DOCX, or Image (up to 25 MB; ≤ 5 MB processes instantly)",
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);

  const handleFiles = (incoming: FileList | null) => {
    if (!incoming || !incoming.length) return;
    const list = Array.from(incoming);
    onFilesChange(multiple ? list : [list[0]]);
  };

  return (
    <div className="space-y-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          handleFiles(e.dataTransfer.files);
        }}
        onClick={() => inputRef.current?.click()}
        className={`cursor-pointer rounded-xl border-2 border-dashed p-6 text-center transition ${
          dragging
            ? "border-blue-500 bg-blue-50/70 dark:bg-blue-950/30"
            : "border-slate-300 bg-white hover:border-blue-400 dark:border-slate-700 dark:bg-slate-900"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple={multiple}
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
        <Upload className="mx-auto mb-2 h-8 w-8 text-blue-600 dark:text-blue-400" />
        <p className="text-sm font-medium text-slate-800 dark:text-slate-100">{label}</p>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{hint}</p>
      </div>

      {files.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {files.map((f, idx) => (
            <div
              key={`${f.name}-${idx}`}
              className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <FileText className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
              <span className="max-w-[200px] truncate font-medium">{f.name}</span>
              <span className="text-slate-400">({(f.size / 1024 / 1024).toFixed(2)} MB)</span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onFilesChange(files.filter((_, i) => i !== idx));
                }}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-700"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
