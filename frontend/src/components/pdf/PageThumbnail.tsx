import React from "react";
import { Check, Copy, RotateCw, Trash2 } from "lucide-react";

interface PageThumbnailProps {
  pageNumber: number;
  src?: string;
  rotation?: number;
  selected?: boolean;
  onSelect?: () => void;
  onRotate?: () => void;
  onDuplicate?: () => void;
  onDelete?: () => void;
  compact?: boolean;
  badgeText?: string;
}

export const PageThumbnail: React.FC<PageThumbnailProps> = ({
  pageNumber,
  src,
  rotation = 0,
  selected = false,
  onSelect,
  onRotate,
  onDuplicate,
  onDelete,
  compact = false,
  badgeText,
}) => {
  return (
    <div
      onClick={onSelect}
      className={`group relative flex flex-col overflow-hidden rounded-xl border bg-white p-2 transition dark:bg-slate-900 ${
        onSelect ? "cursor-pointer" : ""
      } ${
        selected
          ? "border-blue-600 ring-2 ring-blue-500/30"
          : "border-slate-200 hover:border-blue-400 dark:border-slate-800"
      }`}
    >
      <div
        className={`relative flex items-center justify-center overflow-hidden rounded-lg bg-slate-100 dark:bg-slate-950 ${
          compact ? "h-28" : "h-40"
        }`}
      >
        {src ? (
          <img
            src={src}
            alt={`Page ${pageNumber}`}
            style={{ transform: `rotate(${rotation}deg)` }}
            className="max-h-full max-w-full object-contain transition-transform duration-200"
          />
        ) : (
          <span className="text-xs font-semibold text-slate-400">Blank Page</span>
        )}
        {selected && (
          <span className="absolute right-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-blue-600 text-white shadow">
            <Check className="h-3 w-3" />
          </span>
        )}
        {badgeText && (
          <span className="absolute left-1.5 top-1.5 rounded bg-slate-900/75 px-1.5 py-0.5 text-[10px] font-semibold text-white">
            {badgeText}
          </span>
        )}
      </div>

      <div className="mt-2 flex items-center justify-between gap-1">
        <span className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">
          {pageNumber === 0 ? "Blank" : `Page ${pageNumber}`}
          {rotation ? ` · ${rotation}°` : ""}
        </span>
        {(onRotate || onDuplicate || onDelete) && (
          <div className="flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
            {onRotate && (
              <button
                type="button"
                onClick={onRotate}
                title="Rotate 90°"
                className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-blue-600 dark:hover:bg-slate-800"
              >
                <RotateCw className="h-3 w-3" />
              </button>
            )}
            {onDuplicate && (
              <button
                type="button"
                onClick={onDuplicate}
                title="Duplicate page"
                className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-blue-600 dark:hover:bg-slate-800"
              >
                <Copy className="h-3 w-3" />
              </button>
            )}
            {onDelete && (
              <button
                type="button"
                onClick={onDelete}
                title="Delete page"
                className="rounded p-1 text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-950/50"
              >
                <Trash2 className="h-3 w-3" />
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
