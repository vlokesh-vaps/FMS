import React, { useRef, useState } from "react";
import { FileUp, Upload } from "lucide-react";

interface FileUploadZoneProps {
  accept: string;
  multiple?: boolean;
  maxSizeLabel?: string;
  formatsLabel?: string;
  title?: string;
  subtitle?: string;
  onFilesSelected: (files: File[]) => void;
  disabled?: boolean;
}

export const FileUploadZone: React.FC<FileUploadZoneProps> = ({
  accept,
  multiple = false,
  maxSizeLabel = "Max 25 MB per file",
  formatsLabel = "PDF, DOCX, Images",
  title = "Select files to get started",
  subtitle = "or drag and drop your document(s) here",
  onFilesSelected,
  disabled = false,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);

  const handleIncoming = (list: FileList | null) => {
    if (!list || !list.length || disabled) return;
    const arr = Array.from(list);
    onFilesSelected(multiple ? arr : [arr[0]]);
  };

  return (
    <div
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
      className={`group relative flex min-h-[260px] cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed p-8 text-center transition ${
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

      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#d6e5f5] text-[#0463c2] transition group-hover:scale-105 dark:bg-[#0d4073] dark:text-sky-300">
        {dragging ? <FileUp className="h-7 w-7" /> : <Upload className="h-7 w-7" />}
      </div>

      <h3 className="text-base font-bold text-[#0d4073] dark:text-slate-100">{title}</h3>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{subtitle}</p>

      <button
        type="button"
        disabled={disabled}
        className="mt-5 inline-flex items-center gap-2 rounded-xl bg-[#0463c2] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-[#0d4073]"
      >
        <Upload className="h-4 w-4" />
        {multiple ? "Select Files" : "Select File"}
      </button>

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
