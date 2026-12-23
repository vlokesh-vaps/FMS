import React from "react";
import { ArrowLeft, FileText, Lock, Moon, RotateCcw, Sparkles, Sun } from "lucide-react";
import type { ThemeMode } from "../types/ai";

export type WorkspaceSection = "ai" | "pdf" | "monitor";

interface WorkspaceLayoutProps {
  title: string;
  subtitle?: string;
  section: WorkspaceSection;
  onSectionChange: (s: WorkspaceSection) => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  showBack: boolean;
  onBack: () => void;
  onReset: () => void;
  isEmbedded: boolean;
  children: React.ReactNode;
}

export const WorkspaceLayout: React.FC<WorkspaceLayoutProps> = ({
  title,
  subtitle,
  section,
  onSectionChange,
  theme,
  onToggleTheme,
  showBack,
  onBack,
  onReset,
  isEmbedded,
  children,
}) => {
  return (
    <div className="min-h-screen w-full bg-[#ecf0f5] text-[#0d4073] dark:bg-[#061526] dark:text-slate-100">
      <header className="sticky top-0 z-20 shadow-md">
        <div className="flex flex-wrap items-stretch bg-[#3a5999] text-white">
          {/* Left Primary Brand Strip (#0463c2 with #ff9800 accent bar) */}
          <div className="flex items-center gap-3 bg-[#0463c2] px-4 py-2.5 sm:min-w-[230px]">
            {showBack && (
              <button
                type="button"
                onClick={onBack}
                className="inline-flex items-center gap-1 rounded-md border border-white/30 bg-[#205081]/60 px-2 py-1 text-xs font-semibold text-white hover:bg-[#0d4073]"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Back
              </button>
            )}
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-extrabold tracking-wide text-white">FMS</span>
                <span className="h-0.5 w-5 rounded-full bg-[#ff9800]" />
              </div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#d6e5f5]">
                Document Suite
              </p>
            </div>
          </div>

          {/* Right Header Bar (#3a5999) */}
          <div className="flex flex-1 flex-wrap items-center justify-between gap-3 px-4 py-2.5">
            <div>
              <h1 className="text-sm font-bold uppercase tracking-wide text-white sm:text-base">
                {title}
              </h1>
              {subtitle && <p className="text-[11px] text-[#d6e5f5]">{subtitle}</p>}
            </div>

            <div className="flex items-center gap-2">
              {!isEmbedded && (
                <div className="flex rounded-lg border border-white/20 bg-[#0d4073]/70 p-0.5">
                  <button
                    type="button"
                    onClick={() => onSectionChange("pdf")}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                      section === "pdf"
                        ? "bg-[#0463c2] text-white shadow-sm ring-1 ring-[#ff9800]/80"
                        : "text-[#d6e5f5] hover:bg-[#205081] hover:text-white"
                    }`}
                  >
                    <FileText className="h-3.5 w-3.5" /> FMS Tools
                  </button>
                  <button
                    type="button"
                    onClick={() => onSectionChange("ai")}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                      section === "ai"
                        ? "bg-[#0463c2] text-white shadow-sm ring-1 ring-[#ff9800]/80"
                        : "text-[#d6e5f5] hover:bg-[#205081] hover:text-white"
                    }`}
                  >
                    <Sparkles className="h-3.5 w-3.5" /> AI Intelligence
                  </button>
                  <button
                    type="button"
                    onClick={() => onSectionChange("monitor")}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                      section === "monitor"
                        ? "bg-[#0463c2] text-white shadow-sm ring-1 ring-[#ff9800]/80"
                        : "text-[#d6e5f5] hover:bg-[#205081] hover:text-white"
                    }`}
                  >
                    <Lock className="h-3.5 w-3.5" /> Monitor
                  </button>
                </div>
              )}

              <button
                type="button"
                onClick={onReset}
                title="Reset workspace"
                className="inline-flex items-center gap-1 rounded-lg border border-white/25 bg-[#205081] px-2.5 py-1.5 text-xs font-medium text-white hover:bg-[#0d4073]"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Reset</span>
              </button>
              <button
                type="button"
                onClick={onToggleTheme}
                aria-label="Toggle theme"
                className="rounded-lg border border-white/25 bg-[#205081] p-1.5 text-white hover:bg-[#0d4073]"
              >
                {theme === "dark" ? <Sun className="h-4 w-4 text-[#ff9800]" /> : <Moon className="h-4 w-4" />}
              </button>
            </div>
          </div>
        </div>
        <div className="h-[2px] w-full bg-[#ff9800]" />
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
    </div>
  );
};
