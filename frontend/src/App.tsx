import React, { useEffect, useRef, useState } from "react";
import { AI_FEATURES, FeatureRowList } from "./components/FeatureRowList";
import { AskWorkspace } from "./features/ask/AskWorkspace";
import { ClassificationWorkspace } from "./features/classification/ClassificationWorkspace";
import { ComparisonWorkspace } from "./features/comparison/ComparisonWorkspace";
import { ExtractionWorkspace } from "./features/extraction/ExtractionWorkspace";
import { GenerationWorkspace } from "./features/generation/GenerationWorkspace";
import { MonitorWorkspace } from "./features/monitor/MonitorWorkspace";
import { PdfToolsWorkspace } from "./features/pdf-tools/PdfToolsWorkspace";
import { ProofreadingWorkspace } from "./features/proofreading/ProofreadingWorkspace";
import { RedactionWorkspace } from "./features/redaction/RedactionWorkspace";
import { SummaryWorkspace } from "./features/summary/SummaryWorkspace";
import { TranslationWorkspace } from "./features/translation/TranslationWorkspace";
import { TtsWorkspace } from "./features/tts/TtsWorkspace";
import { useIframeBridge } from "./hooks/useIframeBridge";
import { WorkspaceLayout, type WorkspaceSection } from "./layouts/WorkspaceLayout";
import { clearAccessToken, setAccessToken } from "./services/apiClient";
import type { FeatureId, ThemeMode } from "./types/ai";

const ALL_FEATURE_IDS: FeatureId[] = AI_FEATURES.map((f) => f.id);

export const App: React.FC = () => {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const isEmbedded = typeof window !== "undefined" && window.parent !== window;
  const pathname = typeof window !== "undefined" ? window.location.pathname : "/";
  const initialSection: WorkspaceSection = isEmbedded
    ? "ai"
    : pathname.startsWith("/monitor")
    ? "monitor"
    : pathname.startsWith("/ai")
    ? "ai"
    : "pdf";

  const [section, setSection] = useState<WorkspaceSection>(initialSection);
  const [activeFeature, setActiveFeature] = useState<FeatureId | null>(null);
  const [allowedFeatures, setAllowedFeatures] = useState<FeatureId[]>(ALL_FEATURE_IDS);
  const [theme, setTheme] = useState<ThemeMode>("light");
  const [resetKey, setResetKey] = useState(0);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  const handleReset = () => {
    setActiveFeature(null);
    setResetKey((k) => k + 1);
  };

  const { emit } = useIframeBridge(rootRef, {
    onInit: (payload) => {
      if (payload.token) setAccessToken(payload.token, payload.correlationId || "");
      if (payload.allowedFeatures?.length) setAllowedFeatures(payload.allowedFeatures);
      if (payload.theme) setTheme(payload.theme);
    },
    onTenantContext: (payload) => {
      if (payload.token) setAccessToken(payload.token);
      if (payload.allowedFeatures?.length) setAllowedFeatures(payload.allowedFeatures);
    },
    onTheme: (next) => setTheme(next),
    onLanguage: () => { },
    onOpenFeature: (f) => {
      setSection("ai");
      setActiveFeature(f);
    },
    onReset: () => {
      clearAccessToken();
      handleReset();
    },
  });

  const selectFeature = (id: FeatureId) => {
    setActiveFeature(id);
    emit("FEATURE_SELECTED", { feature: id });
  };

  const currentDef = AI_FEATURES.find((f) => f.id === activeFeature);
  const title =
    section === "monitor"
      ? "Project Monitor"
      : section === "pdf"
      ? "FMS Tools"
      : currentDef
        ? currentDef.title
        : "AI Document Intelligence";
  const subtitle =
    section === "monitor"
      ? "Password-protected logs, encrypted audit vault, and real-time operation telemetry."
      : section === "pdf"
      ? "Organize, convert, edit, and secure your PDF documents."
      : currentDef
        ? currentDef.description
        : "Select an AI capability below, upload your document(s), and process securely.";

  return (
    <div ref={rootRef}>
      <WorkspaceLayout
        title={title}
        subtitle={subtitle}
        section={section}
        onSectionChange={(s) => {
          setSection(s);
          setActiveFeature(null);
          if (!isEmbedded && typeof window !== "undefined") {
            const nextPath = s === "monitor" ? "/monitor" : s === "ai" ? "/ai" : "/";
            window.history.replaceState(null, "", nextPath);
          }
        }}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
        showBack={section === "ai" && Boolean(activeFeature)}
        onBack={() => setActiveFeature(null)}
        onReset={handleReset}
        isEmbedded={isEmbedded}
      >
        <div key={resetKey}>
          {section === "monitor" ? (
            <MonitorWorkspace />
          ) : section === "pdf" ? (
            <PdfToolsWorkspace />
          ) : (
            <>
              {!activeFeature && (
                <FeatureRowList allowedFeatures={allowedFeatures} onSelect={selectFeature} />
              )}
              {activeFeature === "summary" && <SummaryWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "ask" && <AskWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "comparison" && <ComparisonWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "extraction" && <ExtractionWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "proofreading" && <ProofreadingWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "classification" && <ClassificationWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "redaction" && <RedactionWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "generation" && <GenerationWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "tts" && <TtsWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
              {activeFeature === "translation" && <TranslationWorkspace onEmit={emit} onBack={() => setActiveFeature(null)} />}
            </>
          )}
        </div>
      </WorkspaceLayout>
    </div>
  );
};

export default App;
