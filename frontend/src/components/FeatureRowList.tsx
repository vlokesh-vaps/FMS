import React, { useMemo, useState } from "react";
import {
  ArrowRight,
  FilePlus2,
  FileSearch,
  GitCompare,
  Languages,
  MessageSquareText,
  Search,
  ShieldAlert,
  Sparkles,
  SpellCheck,
  Tags,
  Volume2,
} from "lucide-react";
import type { FeatureId } from "../types/ai";

export interface FeatureRowDef {
  id: FeatureId;
  group: "Core AI Suite" | "Document Utilities";
  title: string;
  description: string;
  formats: string;
  badge: string;
  icon: React.ComponentType<{ className?: string }>;
  accent: string;
}

export const AI_FEATURES: FeatureRowDef[] = [
  {
    id: "comparison",
    group: "Core AI Suite",
    title: "AI Document Comparison",
    description: "Compare PDF vs PDF, DOCX vs DOCX, or PDF vs DOCX with deterministic & semantic diffs.",
    formats: "PDF, DOCX",
    badge: "Similarity %",
    icon: GitCompare,
    accent: "bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400",
  },
  {
    id: "extraction",
    group: "Core AI Suite",
    title: "AI Data Extraction",
    description: "Extract names, dates, amounts, invoices, or custom templates with OCR & Excel/CSV/JSON export.",
    formats: "PDF, DOCX, Images (OCR)",
    badge: "Single & Bulk",
    icon: FileSearch,
    accent: "bg-amber-50 text-amber-600 dark:bg-amber-950/60 dark:text-amber-400",
  },
  {
    id: "proofreading",
    group: "Core AI Suite",
    title: "AI Document Proofreading",
    description: "Fix grammar, spelling, punctuation, and business tone with accept/reject review & DOCX/PDF export.",
    formats: "PDF, DOCX",
    badge: "Review & Export",
    icon: SpellCheck,
    accent: "bg-purple-50 text-purple-600 dark:bg-purple-950/60 dark:text-purple-400",
  },
  {
    id: "classification",
    group: "Core AI Suite",
    title: "AI Smart Document Classification",
    description: "Detect document type, department, category, tags, and recommended FMS folder without moving files.",
    formats: "PDF, DOCX, Images",
    badge: "Single & Bulk",
    icon: Tags,
    accent: "bg-sky-50 text-sky-600 dark:bg-sky-950/60 dark:text-sky-400",
  },
  {
    id: "redaction",
    group: "Core AI Suite",
    title: "AI Sensitive Data Detection & Redaction",
    description: "Detect Aadhaar, PAN, phone, email, bank account, IFSC & custom patterns with permanent PDF redaction.",
    formats: "PDF",
    badge: "Permanent & Verified",
    icon: ShieldAlert,
    accent: "bg-rose-50 text-rose-600 dark:bg-rose-950/60 dark:text-rose-400",
  },
  {
    id: "generation",
    group: "Core AI Suite",
    title: "AI Document Generation",
    description: "Draft letters, notices, circulars, reports, minutes, HR docs & policies with live preview/edit.",
    formats: "DOCX, PDF Export",
    badge: "Templates + AI",
    icon: FilePlus2,
    accent: "bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400",
  },
  {
    id: "summary",
    group: "Document Utilities",
    title: "AI Document Summary",
    description: "Upload a document (≤ 5 MB instant) for an executive summary, key takeaways, and action items.",
    formats: "PDF, DOCX, Images",
    badge: "≤ 5 MB Instant",
    icon: Sparkles,
    accent: "bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400",
  },
  {
    id: "ask",
    group: "Document Utilities",
    title: "AI Ask My Documents",
    description: "Upload 1–5 documents and chat with AI to get grounded answers with source page citations.",
    formats: "PDF, DOCX, Images",
    badge: "Document Q&A",
    icon: MessageSquareText,
    accent: "bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400",
  },
  {
    id: "tts",
    group: "Document Utilities",
    title: "AI Text-to-Speech",
    description: "Convert uploaded documents or text into spoken MP3 audio in English and Indian languages.",
    formats: "PDF, DOCX, Text",
    badge: "MP3 Audio",
    icon: Volume2,
    accent: "bg-teal-50 text-teal-600 dark:bg-teal-950/60 dark:text-teal-400",
  },
  {
    id: "translation",
    group: "Document Utilities",
    title: "AI Document Translation",
    description: "Translate DOCX documents into Hindi, Tamil, Telugu, Kannada, Malayalam, Bengali & more.",
    formats: "DOCX Only",
    badge: "Azure / Google",
    icon: Languages,
    accent: "bg-violet-50 text-violet-600 dark:bg-violet-950/60 dark:text-violet-400",
  },
];

interface FeatureRowListProps {
  allowedFeatures: FeatureId[];
  onSelect: (id: FeatureId) => void;
}

export const FeatureRowList: React.FC<FeatureRowListProps> = ({ allowedFeatures, onSelect }) => {
  const [search, setSearch] = useState("");

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return AI_FEATURES.filter(
      (f) =>
        (allowedFeatures.includes(f.id) || (allowedFeatures as string[]).includes("*")) &&
        (!q || `${f.title} ${f.description} ${f.formats}`.toLowerCase().includes(q))
    );
  }, [allowedFeatures, search]);

  const groups: Array<"Core AI Suite" | "Document Utilities"> = ["Core AI Suite", "Document Utilities"];

  return (
    <div className="mx-auto max-w-[1160px] space-y-6">
      <div className="vts-card flex flex-col justify-between gap-3 p-4 shadow-sm sm:flex-row sm:items-center">
        <div>
          <h2 className="text-sm font-extrabold uppercase tracking-wide text-[#3a5999] dark:text-white">
            AI Document Intelligence Suite
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-300">
            Select an AI workflow to open its dedicated upload, configuration, and processing workspace.
          </p>
        </div>
        <div className="relative w-full sm:w-72">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search AI features…"
            className="w-full rounded-xl border border-[#d9dce1] bg-[#ecf0f5]/60 py-1.5 pl-9 pr-3 text-xs outline-none focus:border-[#0463c2] dark:border-slate-700 dark:bg-slate-800"
          />
        </div>
      </div>

      {groups.map((grp) => {
        const items = visible.filter((f) => f.group === grp);
        if (!items.length) return null;
        return (
          <section key={grp} className="space-y-3">
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-extrabold uppercase tracking-wider text-[#3a5999] dark:text-sky-300">
                  {grp}
                </h3>
                <span className="text-xs font-semibold text-[#0d4073]/70 dark:text-slate-400">{items.length} tools</span>
              </div>
              <div className="vts-divider" />
            </div>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {items.map((feature) => {
                const Icon = feature.icon;
                return (
                  <button
                    key={feature.id}
                    type="button"
                    onClick={() => onSelect(feature.id)}
                    className="vts-card group flex flex-col justify-between p-5 text-left shadow-sm transition hover:-translate-y-0.5 hover:shadow-md"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <div className={`flex h-11 w-11 items-center justify-center rounded-xl ${feature.accent}`}>
                          <Icon className="h-5 w-5" />
                        </div>
                        <span className="rounded-full bg-[#ecf0f5] px-2.5 py-0.5 text-[11px] font-semibold text-[#0d4073] dark:bg-slate-800 dark:text-slate-300">
                          {feature.badge}
                        </span>
                      </div>
                      <h4 className="mt-4 text-sm font-bold text-[#0d4073] group-hover:text-[#0463c2] dark:text-slate-100 dark:group-hover:text-sky-300">
                        {feature.title}
                      </h4>
                      <p className="mt-1.5 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                        {feature.description}
                      </p>
                    </div>
                    <div className="mt-4 flex items-center justify-between border-t border-[#ff9800]/60 pt-3 text-xs">
                      <span className="font-medium text-slate-400">{feature.formats}</span>
                      <span className="inline-flex items-center gap-1 font-semibold text-[#0463c2] dark:text-sky-300">
                        Open <ArrowRight className="h-3.5 w-3.5 transition group-hover:translate-x-0.5" />
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </section>
        );
      })}
    </div>
  );
};
