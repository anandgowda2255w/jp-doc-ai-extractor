export type Mode = "hybrid" | "llm" | "rules";

export interface Fields {
  document_type: string | null;
  document_number: string | null;
  issue_date: string | null;
  due_date: string | null;
  vendor_name: string | null;
  registration_number: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
}
export type FieldKey = keyof Fields;

export interface Issue {
  field: FieldKey;
  level: "error" | "warning" | "confirm";
  message: string;
}

export interface DocSummary {
  id: number;
  filename: string;
  created_at: string;
  status: "review" | "approved";
  fields: Fields | null;
  issues: Issue[] | null;
  method: string;
}

export type Row = {
  description: string;
  quantity: number;
  unit_price: number;
  amount: number;
  tax_rate: number | null;
};
export type Region = { box: number[]; page: number; score: number };
export interface Doc extends DocSummary {
  revision: number;
  details: {
    pages?: number;
    items?: Row[];
    regions?: Region[];
    evidence?: Partial<Record<FieldKey, Region>>;
    attempts?: { method: string; rank: number[] }[];
    revisions?: unknown[];
  };
  ocr_text: string;
  ocr_source: "text-layer" | "ocr";
  ocr_conf: number | null;
  seconds: number;
}

export interface ToolCall {
  tool: string;
  args: Record<string, unknown>;
  results: unknown;
}

export interface Answer {
  answer: string;
  tool_calls: ToolCall[];
  cited_documents: number[];
  provider: string;
}

export interface LlmInfo {
  provider?: string;
  model?: string;
  detected_by?: string;
  error?: string;
  stats?: { health: string; requests: number; avg_latency_ms: number };
}

export interface Evaluation {
  benchmark?: {
    ext: string;
    stage: string;
    accuracy: number;
    perfect: number;
    f1: number;
  }[];
  documents: number;
  summary: {
    set: string;
    mode: string;
    field_accuracy: number;
    perfect_documents: number;
    per_field: Record<FieldKey, number>;
  }[];
  timing: Record<string, { ocr: number | null; llm: number | null }>;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public issues?: Issue[],
    public needsConfirmation = false,
    public status = 0,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init);
  if (!res.ok) {
    let message = `${res.status}`;
    let issues: Issue[] | undefined;
    let confirm = false;
    try {
      const d = (await res.json()).detail;
      message = typeof d === "string" ? d : (d?.message ?? JSON.stringify(d));
      issues = typeof d === "object" ? d?.issues : undefined;
      confirm = Boolean(d?.needs_confirmation);
    } catch {
      /* not JSON */
    }
    throw new ApiError(message, issues, confirm, res.status);
  }
  return res.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => request<{ llm: LlmInfo; embedding_model: string }>("/health"),
  labels: () => request<Record<FieldKey, string>>("/fields"),
  list: () => request<DocSummary[]>("/documents"),
  get: (id: number) => request<Doc>(`/documents/${id}`),
  previewUrl: (id: number) => `/api/documents/${id}/preview`,
  upload: (file: File, mode: Mode, retry: boolean) => {
    const form = new FormData();
    form.append("file", file);
    return request<Doc>(`/documents?mode=${mode}&retry=${retry}`, {
      method: "POST",
      body: form,
    });
  },
  samples: () => request<string[]>("/samples"),
  processSample: (name: string, mode: Mode, retry: boolean) =>
    request<Doc>(`/samples/${name}?mode=${mode}&retry=${retry}`, {
      method: "POST",
    }),
  review: (
    id: number,
    fields: Record<string, string | null>,
    approve: boolean,
    items: Row[],
    confirm: boolean,
    revision: number,
  ) =>
    request<Doc>(
      `/documents/${id}`,
      json("PUT", { fields, approve, items, confirm, revision }),
    ),
  reopen: (id: number, revision: number) =>
    request<Doc>(`/documents/${id}/reopen?revision=${revision}`, { method: "POST" }),
  remove: (id: number, revision: number) =>
    request<{ deleted: number }>(`/documents/${id}?revision=${revision}`, { method: "DELETE" }),
  ask: (question: string) =>
    request<Answer>("/ask", json("POST", { question })),
  evaluation: () => request<Evaluation>("/evaluation"),
};
