import React from "react";
import { ChevronRight } from "lucide-react";

interface ToolWorkspaceShellProps {
  sectionLabel: "FMS Tools" | "AI Intelligence";
  toolTitle: string;
  toolDescription: string;
  onBackToHome: () => void;
  centerContent: React.ReactNode;
  rightPanel?: React.ReactNode;
  bottomContent?: React.ReactNode;
}

export const ToolWorkspaceShell: React.FC<ToolWorkspaceShellProps> = ({
  sectionLabel,
  toolTitle,
  toolDescription,
  onBackToHome,
  centerContent,
  rightPanel,
  bottomContent,
}) => {
  return (
    <div className="mx-auto max-w-[1160px] space-y-6">
      {/* TOP: Breadcrumb + Title + Short Description */}
      <div className="space-y-1.5 border-b-2 border-[#ff9800] pb-4">
        <nav className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
          <button
            type="button"
            onClick={onBackToHome}
            className="font-semibold text-[#3a5999] hover:text-[#0463c2] dark:text-sky-300"
          >
            Home
          </button>
          <ChevronRight className="h-3.5 w-3.5" />
          <button
            type="button"
            onClick={onBackToHome}
            className="font-semibold text-[#3a5999] hover:text-[#0463c2] dark:text-sky-300"
          >
            {sectionLabel}
          </button>
          <ChevronRight className="h-3.5 w-3.5" />
          <span className="font-bold text-[#0d4073] dark:text-slate-100">{toolTitle}</span>
        </nav>
        <h2 className="text-xl font-extrabold uppercase tracking-tight text-[#3a5999] dark:text-white">
          {toolTitle}
        </h2>
        <p className="text-sm text-slate-600 dark:text-slate-300">{toolDescription}</p>
      </div>

      {/* CENTER + RIGHT PANEL */}
      <div className={`grid gap-6 ${rightPanel ? "lg:grid-cols-12" : ""}`}>
        <div className={rightPanel ? "space-y-5 lg:col-span-8" : "space-y-5"}>
          {centerContent}
        </div>
        {rightPanel && (
          <aside className="lg:col-span-4">
            <div className="vts-card sticky top-20 p-5 shadow-sm">
              {rightPanel}
            </div>
          </aside>
        )}
      </div>

      {/* BOTTOM: Timeline / Result / Error */}
      {bottomContent && <div>{bottomContent}</div>}
    </div>
  );
};
