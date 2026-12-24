import React, { useRef, useState } from "react";
import { FileUp, FolderOpen, Upload } from "lucide-react";

interface FileUploadZoneProps {
  accept: string;
  multiple?: boolean;
  allowFolder?: boolean;
  maxSizeLabel?: string;
  formatsLabel?: string;
  title?: string;
  subtitle?: string;
  onFilesSelected: (files: File[]) => void;
  disabled?: boolean;
}

function filterFilesByAccept(files: File[], accept: string): File[] {
  const tokens = accept
    .split(",")
    .map((t) => t.trim().toLowerCase())
    .filter(Boolean);
  if (!tokens.length) return files;
  return files.filter((file) => {
    if (file.name.startsWith(".")) return false;
    const lowerName = file.name.toLowerCase();
    const mime = (file.type || "").toLowerCase();
    return tokens.some((tok) => {
      if (tok.startsWith(".")) return lowerName.endsWith(tok);
      if (tok.endsWith("/*")) return mime.startsWith(tok.slice(0, -1));
      if (tok === "application/pdf") return mime === "application/pdf" || lowerName.endsWith(".pdf");
      return mime === tok;
    });
  });
}

export const FileUploadZone: React.FC<FileUploadZoneProps> = ({
  accept,
  multiple = false,
  allowFolder,
  maxSizeLabel = "Max 100 MB per file · Up to 250 files/batch",
  formatsLabel = "PDF, DOCX, Images",
  title = "Select files to get started",
  subtitle = "Drag and drop files, or choose files / a folder below",
  onFilesSelected,
  disabled = false,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const folderEnabled = allowFolder ?? multiple;

  const handleIncoming = (list: FileList | null, fromFolder = false) => {
    if (!list || !list.length || disabled) return;
    let arr = Array.from(list);
    if (fromFolder) {
      const matched = filterFilesByAccept(arr, accept);
      if (matched.length) arr = matched;
    }
    onFilesSelected(multiple ? arr : [arr[0]]);
  };

  return (
    <div
      role="region"
      tabIndex={disabled ? -1 : 0}
      aria-label={title}
      onKeyDown={(e) => {
        if (!disabled && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          inputRef.current?.click();
        }
      }}
      onDragOver={(e) => {
        e.preventDefault();
        if (!disabled) setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        handleIncoming(e.dataTransfer.files);
      }}
      onClick={() => !disabled && inputRef.current?.click()}
      className={`group relative flex min-h-[260px] cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed p-8 text-center outline-none transition focus-visible:ring-2 focus-visible:ring-[#0463c2] ${
        disabled ? "cursor-not-allowed opacity-60" : ""
      } ${
        dragging
          ? "border-[#0463c2] bg-[#d6e5f5]/50 dark:border-[#0463c2] dark:bg-[#0d4073]/50"
          : "border-[#b9c6d8] border-t-[3px] border-t-[#0463c2] bg-white hover:border-[#0463c2] hover:bg-[#f6f9fd] dark:border-slate-700 dark:border-t-[#0463c2] dark:bg-[#0b223d] dark:hover:border-[#0463c2]"
      }`}
    >
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={multiple}
        disabled={disabled}
        className="hidden"
        onChange={(e) => {
          handleIncoming(e.target.files);
          e.target.value = "";
        }}
      />
      {folderEnabled && (
        <input
          ref={folderInputRef}
          type="file"
          multiple
          disabled={disabled}
          className="hidden"
          {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
          onChange={(e) => {
            handleIncoming(e.target.files, true);
            e.target.value = "";
          }}
        />
      )}

      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#d6e5f5] text-[#0463c2] transition group-hover:scale-105 dark:bg-[#0d4073] dark:text-sky-300">
        {dragging ? <FileUp className="h-7 w-7" /> : <Upload className="h-7 w-7" />}
      </div>

      <h3 className="text-base font-bold text-[#0d4073] dark:text-slate-100">{title}</h3>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{subtitle}</p>

      <div className="mt-5 flex flex-wrap items-center justify-center gap-2.5">
        <button
          type="button"
          disabled={disabled}
          onClick={(e) => {
            e.stopPropagation();
            if (!disabled) inputRef.current?.click();
          }}
          className="inline-flex items-center gap-2 rounded-xl bg-[#0463c2] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-[#0d4073]"
        >
          <Upload className="h-4 w-4" />
          {multiple ? "Select Files" : "Select File"}
        </button>

        {folderEnabled && (
          <button
            type="button"
            disabled={disabled}
            onClick={(e) => {
              e.stopPropagation();
              if (!disabled) folderInputRef.current?.click();
            }}
            className="inline-flex items-center gap-2 rounded-xl border border-[#b9c6d8] bg-white px-4 py-2.5 text-sm font-semibold text-[#0d4073] shadow-sm transition hover:border-[#0463c2] hover:bg-[#f6f9fd] dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            <FolderOpen className="h-4 w-4 text-[#0463c2] dark:text-sky-300" />
            Upload Folder
          </button>
        )}
      </div>

      <div className="mt-5 flex flex-wrap items-center justify-center gap-2 text-[11px] font-medium text-slate-500 dark:text-slate-400">
        <span className="rounded-md bg-slate-100 px-2.5 py-1 dark:bg-slate-800">
          Supported: {formatsLabel}
        </span>
        <span className="rounded-md bg-slate-100 px-2.5 py-1 dark:bg-slate-800">
          {maxSizeLabel}
        </span>
      </div>
    </div>
  );
};
