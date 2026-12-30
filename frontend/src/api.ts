export type Domain = "language" | "science" | "programming" | "math";
export type Grade = 1 | 2 | 3 | 4;
export type QuestionType = "recall" | "cloze" | "multiple_choice" | "code_output" | "expression";

export interface Deck {
  id: number;
  name: string;
  domain: Domain;
  items: number;
  started: number;
  due: number;
}

export interface Item {
  id: number;
  deck_name: string;
  domain: Domain;
  question_type: QuestionType;
  prompt: string;
  answer: string;
  choices: string[] | null;
  explanation: string | null;
  document_id: number | null;
  source_page: number | null;
  source_quote: string | null;
}

export interface Queue {
  item: Item | null;
  reason: "probe" | "due" | "new" | null;
  due: number;
  new_left_today: number;
  reviewed_today: number;
  next_due_at: string | null;
}

export interface Answer {
  client_event_id: string;
  grade: Grade;
  duration_ms: number;
  typed_answer: string | null;
}

export interface ReviewResult {
  reviewed_at: string;
  next_due_at: string;
}

export interface ImportResult {
  deck_id: number;
  deck_name: string;
  imported: number;
  duplicates: number;
  skipped: { line: number; reason: string }[];
}

export interface DayCount {
  day: string;
  count: number;
  correct: number | null;
}

export interface Progress {
  items: number;
  started: number;
  reviews: number;
  history: DayCount[];
  forecast: DayCount[];
  calibration: {
    reviews: number;
    required: number;
    predicted: number | null;
    actual: number | null;
    actual_low: number | null;
    actual_high: number | null;
  };
  experiment_items: Record<string, number>;
  probes_answered: number;
}

export interface SourceDocument {
  id: number;
  deck_id: number;
  deck_name: string;
  domain: Domain;
  filename: string;
  kind: "pdf" | "text" | "word" | "slides";
  pages: number;
  pages_without_text: number;
}

export interface GenerationOptions {
  api_available: boolean;
  model: string;
  max_pages: number;
  max_questions: number;
}

export interface PageRange {
  first_page: number;
  last_page: number;
  question_count: number;
}

export interface Estimate {
  input_tokens: number;
  low_usd: number | null;
  high_usd: number | null;
}

export interface Job extends PageRange {
  id: number;
  document_id: number;
  mode: "manual" | "api";
  status: "waiting" | "running" | "done" | "failed";
  error: string | null;
  model: string | null;
  cost_usd: number | null;
  malformed: number;
  created_at: string;
}

export interface ListedJob extends Job {
  /** Questions that still wait for a decision. */
  pending: number;
}

export interface DraftContent {
  prompt: string;
  answer: string;
  choices: string[];
  accepted_answers: string[];
  explanation: string;
}

export interface Draft extends DraftContent {
  id: number;
  concept: string | null;
  question_type: QuestionType;
  source_page: number;
  source_quote: string;
  verification: "found" | "not_found" | "unchecked";
  problem: string | null;
  status: "pending" | "approved" | "rejected";
  rejection_reason: string | null;
  edited: boolean;
}

export interface Edge {
  prerequisite_id: number;
  prerequisite: string;
  concept_id: number;
  concept: string;
}

export interface JobDetail {
  job: Job;
  filename: string;
  kind: SourceDocument["kind"];
  deck_id: number;
  deck_name: string;
  drafts: Draft[];
  edges: Edge[];
}

export interface Quality {
  domain: Domain;
  judged: number;
  good: number;
  edited: number;
  rejected: number;
  low: number | null;
  high: number | null;
  experimental: boolean;
}

export type RejectionReason = "wrong" | "not_in_source" | "unclear" | "useless";

/** `code` is "network" when the server could not be reached. */
export class ApiError extends Error {
  constructor(
    readonly code: string,
    readonly line?: number | null,
    readonly reason?: string,
  ) {
    super(code);
  }
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("X-Timezone", Intl.DateTimeFormat().resolvedOptions().timeZone);
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { ...init, headers });
  } catch {
    throw new ApiError("network");
  }
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new ApiError(detail?.code ?? "unexpected", detail?.line, detail?.reason);
  }
  return response;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(path, init);
  return response.status === 204 ? (undefined as T) : response.json();
}

function upload<T>(path: string, file: File, deckName: string, domain: Domain): Promise<T> {
  const form = new FormData();
  form.set("file", file);
  form.set("deck_name", deckName);
  form.set("domain", domain);
  return request<T>(path, { method: "POST", body: form });
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  decks: () => request<Deck[]>("/decks"),
  queue: (deckId: number | null) =>
    request<Queue>(`/review/next${deckId === null ? "" : `?deck_id=${deckId}`}`),
  progress: () => request<Progress>("/progress"),
  review: (itemId: number, answer: Answer) =>
    request<ReviewResult>(`/review/${itemId}`, json("POST", answer)),
  checkAnswer: (itemId: number, typed: string) =>
    request<{ correct: boolean | null }>(
      `/review/${itemId}/check`,
      json("POST", { typed_answer: typed }),
    ),
  answerProbe: (itemId: number, answer: Answer) =>
    request<void>(`/review/${itemId}/probe`, json("POST", answer)),
  importFile: (file: File, deckName: string, domain: Domain) =>
    upload<ImportResult>("/import", file, deckName, domain),

  documents: () => request<SourceDocument[]>("/documents"),
  document: (id: number) => request<SourceDocument>(`/documents/${id}`),
  addDocument: (file: File, deckName: string, domain: Domain) =>
    upload<SourceDocument>("/documents", file, deckName, domain),
  deleteDocument: (id: number) => request<void>(`/documents/${id}`, { method: "DELETE" }),
  page: async (documentId: number, page: number) =>
    (await send(`/documents/${documentId}/pages/${page}`)).blob(),

  generationOptions: () => request<GenerationOptions>("/generation/options"),
  quality: () => request<Quality[]>("/generation/quality"),
  estimate: (documentId: number, range: PageRange) =>
    request<Estimate>(`/documents/${documentId}/estimate`, json("POST", range)),
  jobs: (documentId: number) => request<ListedJob[]>(`/documents/${documentId}/jobs`),
  createJob: (documentId: number, range: PageRange, mode: Job["mode"]) =>
    request<Job>(`/documents/${documentId}/jobs`, json("POST", { ...range, mode })),
  job: (id: number) => request<JobDetail>(`/jobs/${id}`),
  jobRequest: async (id: number) => (await send(`/jobs/${id}/request`)).text(),
  submitReply: (id: number, text: string) =>
    request<Job>(`/jobs/${id}/reply`, json("POST", { text })),
  approveFound: (jobId: number) =>
    request<{ approved: number }>(`/jobs/${jobId}/approve-found`, { method: "POST" }),
  editDraft: (id: number, content: DraftContent) =>
    request<Draft>(`/drafts/${id}`, json("PUT", content)),
  approveDraft: (id: number) => request<Draft>(`/drafts/${id}/approve`, { method: "POST" }),
  rejectDraft: (id: number, reason: RejectionReason) =>
    request<Draft>(`/drafts/${id}/reject`, json("POST", { reason })),
  deleteEdge: (edge: Edge) =>
    request<void>(`/concept-edges/${edge.prerequisite_id}/${edge.concept_id}`, {
      method: "DELETE",
    }),
};
