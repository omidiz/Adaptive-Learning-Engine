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

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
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
  return response.status === 204 ? (undefined as T) : response.json();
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
  importFile: (file: File, deckName: string, domain: Domain) => {
    const form = new FormData();
    form.set("file", file);
    form.set("deck_name", deckName);
    form.set("domain", domain);
    return request<ImportResult>("/import", { method: "POST", body: form });
  },
};
