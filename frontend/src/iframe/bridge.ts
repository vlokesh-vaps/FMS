import type { FeatureId, ThemeMode } from "../types/ai";

export type ParentToIframeType =
  | "INIT_APPLICATION"
  | "SET_TENANT_CONTEXT"
  | "SET_THEME"
  | "SET_LANGUAGE"
  | "OPEN_FEATURE"
  | "RESET_APPLICATION";

export type IframeToParentType =
  | "APPLICATION_READY"
  | "FEATURE_SELECTED"
  | "PROCESSING_STARTED"
  | "PROCESSING_COMPLETED"
  | "DOCUMENT_GENERATED"
  | "DOWNLOAD_REQUESTED"
  | "RESIZE_REQUESTED"
  | "APPLICATION_ERROR";

const ALLOWED_PARENT_MESSAGES = new Set<string>([
  "INIT_APPLICATION",
  "SET_TENANT_CONTEXT",
  "SET_THEME",
  "SET_LANGUAGE",
  "OPEN_FEATURE",
  "RESET_APPLICATION",
]);

export interface BridgeMessage<T = Record<string, any>> {
  type: ParentToIframeType | IframeToParentType;
  payload?: T;
  correlationId?: string;
}

export function getAllowedParentOrigins(): string[] {
  const configured =
    (import.meta as any).env?.VITE_ALLOWED_PARENT_ORIGINS ||
    "https://fms.vapstech.com,https://fmsstagging.vapstech.com:5008,https://*.vapstech.com,http://localhost:8765,http://localhost:8010,http://localhost:5173";
  return configured
    .split(",")
    .map((o: string) => o.trim())
    .filter(Boolean);
}

export function isTrustedOrigin(origin: string, allowedOrigins = getAllowedParentOrigins()): boolean {
  if (!origin || origin === "null") return false;
  return allowedOrigins.some((allowed) => {
    if (allowed === origin) return true;
    // Support https://*.vapstech.com wildcard subdomain pattern cleanly
    if (allowed.startsWith("https://*.")) {
      const domain = allowed.slice("https://*.".length);
      return origin.startsWith("https://") && origin.endsWith(`.${domain}`);
    }
    return false;
  });
}

export function validateParentMessage(
  event: MessageEvent,
  allowedOrigins = getAllowedParentOrigins()
): BridgeMessage | null {
  if (!isTrustedOrigin(event.origin, allowedOrigins)) {
    return null;
  }
  const data = event.data;
  if (!data || typeof data !== "object" || typeof data.type !== "string") {
    return null;
  }
  if (!ALLOWED_PARENT_MESSAGES.has(data.type)) {
    return null;
  }
  return {
    type: data.type as ParentToIframeType,
    payload: typeof data.payload === "object" && data.payload !== null ? data.payload : {},
    correlationId: typeof data.correlationId === "string" ? data.correlationId : undefined,
  };
}

export function postToParent(
  type: IframeToParentType,
  payload: Record<string, any> = {},
  targetOrigin: string | null = null
): void {
  if (typeof window === "undefined" || window.parent === window) return;
  const allowed = getAllowedParentOrigins();
  const resolvedOrigin = targetOrigin && isTrustedOrigin(targetOrigin, allowed)
    ? targetOrigin
    : document.referrer
    ? new URL(document.referrer).origin
    : null;

  // Never use wildcard '*' for sensitive or control messages
  if (!resolvedOrigin || !isTrustedOrigin(resolvedOrigin, allowed)) {
    return;
  }
  window.parent.postMessage({ type, payload }, resolvedOrigin);
}

export interface BridgeHandlers {
  onInit: (payload: {
    token?: string;
    miId?: string;
    userId?: string;
    allowedFeatures?: FeatureId[];
    theme?: ThemeMode;
    language?: string;
    correlationId?: string;
  }) => void;
  onTenantContext: (payload: { miId?: string; userId?: string; allowedFeatures?: FeatureId[]; token?: string }) => void;
  onTheme: (theme: ThemeMode) => void;
  onLanguage: (language: string) => void;
  onOpenFeature: (feature: FeatureId) => void;
  onReset: () => void;
}
