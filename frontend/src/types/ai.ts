export type FeatureId =
  | "summary"
  | "ask"
  | "comparison"
  | "extraction"
  | "proofreading"
  | "classification"
  | "redaction"
  | "generation"
  | "tts"
  | "translation";

export type ThemeMode = "light" | "dark";

export interface TenantContextState {
  miId: string;
  userId: string;
  allowedFeatures: FeatureId[];
  theme: ThemeMode;
  language: string;
  correlationId: string;
}

export interface AIJobResponse<T = Record<string, any>> {
  job_id: string;
  feature: string;
  status: "queued" | "processing" | "completed" | "failed" | "cancelled";
  progress: number;
  sync: boolean;
  result?: T;
  download_url?: string;
  download_filename?: string;
  warnings?: string[];
  error?: string;
  correlation_id?: string;
}

export interface AskTurn {
  role: "user" | "assistant";
  content: string;
  citations?: Array<{ filename: string; page: number; quote: string }>;
}
