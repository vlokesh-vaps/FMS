import { useEffect, useRef } from "react";
import {
  type BridgeHandlers,
  postToParent,
  validateParentMessage,
} from "../iframe/bridge";

export function useIframeBridge(
  containerRef: React.RefObject<HTMLElement | null>,
  handlers: BridgeHandlers
) {
  const parentOriginRef = useRef<string | null>(null);
  const handlersRef = useRef(handlers);
  handlersRef.current = handlers;

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      const msg = validateParentMessage(event);
      if (!msg) return;
      parentOriginRef.current = event.origin;

      const p = (msg.payload || {}) as Record<string, any>;
      switch (msg.type) {
        case "INIT_APPLICATION":
          handlersRef.current.onInit({
            token: p.token,
            miId: p.miId || p.MI_ID,
            userId: p.userId,
            allowedFeatures: p.allowedFeatures,
            theme: p.theme,
            language: p.language,
            correlationId: msg.correlationId || p.correlationId,
          });
          break;
        case "SET_TENANT_CONTEXT":
          handlersRef.current.onTenantContext({
            miId: p.miId || p.MI_ID,
            userId: p.userId,
            allowedFeatures: p.allowedFeatures,
            token: p.token,
          });
          break;
        case "SET_THEME":
          if (p.theme === "dark" || p.theme === "light") {
            handlersRef.current.onTheme(p.theme);
          }
          break;
        case "SET_LANGUAGE":
          if (typeof p.language === "string") {
            handlersRef.current.onLanguage(p.language);
          }
          break;
        case "OPEN_FEATURE":
          if (typeof p.feature === "string") {
            handlersRef.current.onOpenFeature(p.feature as any);
          }
          break;
        case "RESET_APPLICATION":
          handlersRef.current.onReset();
          break;
      }
    };

    window.addEventListener("message", onMessage);
    postToParent("APPLICATION_READY", { version: "1.0.0" }, parentOriginRef.current);

    return () => window.removeEventListener("message", onMessage);
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const height = Math.ceil(entry.contentRect.height);
        postToParent("RESIZE_REQUESTED", { height }, parentOriginRef.current);
      }
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [containerRef]);

  return {
    emit: (type: Parameters<typeof postToParent>[0], payload: Record<string, any> = {}) =>
      postToParent(type, payload, parentOriginRef.current),
  };
}
