import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type Answer, type Grade, type Item } from "./api";
import { LoadError } from "./LoadError";
import { Source } from "./Source";
import { number } from "./text";

const GRADES: [Grade, string][] = [
  [1, "یادم نبود"],
  [2, "سخت بود"],
  [3, "خوب"],
  [4, "آسان"],
];
const REASONS = { probe: "آزمون یادآوری ۳۰روزه", due: "موعد مرور", new: "کارت تازه" };
const MAX_DURATION_MS = 10 * 60_000;

interface CardProps {
  item: Item;
  reason: keyof typeof REASONS;
  remaining: number;
  /** `delayMs` is null when the answer did not reschedule the card. */
  onDone: (delayMs: number | null) => Promise<void>;
}

export function Card({ item, reason, remaining, onDone }: CardProps) {
  const [typed, setTyped] = useState("");
  const [revealed, setRevealed] = useState(false);
  /** Whether the typed answer was right; null when only the learner can tell. */
  const [correct, setCorrect] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [choices] = useState(() => shuffled(item.choices ?? []));
  const readStudyTime = useStudyTime();
  // Kept across retries: the server then knows it is the same answer.
  const answer = useRef<Answer | null>(null);

  const reveal = useCallback(
    async (text: string) => {
      setTyped(text);
      if (text.trim() && item.question_type !== "recall") {
        setBusy(true);
        // Without a suggestion the learner can still compare and grade.
        const result = await api.checkAnswer(item.id, text).catch(() => null);
        setCorrect(result?.correct ?? null);
        setBusy(false);
      }
      setRevealed(true);
    },
    [item.id, item.question_type],
  );

  const send = useCallback(async () => {
    if (!answer.current) return;
    setBusy(true);
    setError(null);
    try {
      if (reason === "probe") {
        // A test, not a review: the card keeps its schedule, so there is no new date.
        await api.answerProbe(item.id, answer.current);
        await onDone(null);
      } else {
        const result = await api.review(item.id, answer.current);
        await onDone(Date.parse(result.next_due_at) - Date.parse(result.reviewed_at));
      }
    } catch (e) {
      // Already answered in another tab: move on.
      if (e instanceof ApiError && e.code === "not_due") return onDone(null);
      setError(e);
    } finally {
      setBusy(false);
    }
  }, [item.id, reason, onDone]);

  const grade = useCallback(
    (value: Grade) => {
      if (answer.current) return;
      answer.current = {
        client_event_id: crypto.randomUUID(),
        grade: value,
        duration_ms: Math.min(MAX_DURATION_MS, readStudyTime()),
        typed_answer: typed.trim() ? typed : null,
      };
      void send();
    },
    [readStudyTime, send, typed],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (busy || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target;
      if (target instanceof HTMLElement && target.closest("a, input, select, textarea, summary"))
        return;
      // Persian keyboards send ۱ to ۴.
      const index = Math.max("123456".indexOf(event.key), "۱۲۳۴۵۶".indexOf(event.key));
      if (revealed) {
        const choice = GRADES[index];
        if (choice) grade(choice[0]);
      } else if (event.key === " " || event.key === "Enter") {
        if (target instanceof HTMLElement && target.closest("button")) return;
        event.preventDefault();
        void reveal(typed);
      } else {
        const choice = choices[index];
        if (choice !== undefined) void reveal(choice);
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [busy, revealed, grade, reveal, typed, choices]);

  const suggested: Grade = correct === false ? 1 : 3;
  return (
    <>
      <article className={`card domain-${item.domain}`}>
        <header>
          <span>{item.deck_name}</span>
          <span>{REASONS[reason]}</span>
        </header>
        <p className="prompt" dir="auto">
          {item.prompt}
        </p>
        {revealed && <Revealed item={item} typed={typed} correct={correct} />}
      </article>
      {error ? (
        <LoadError error={error} retry={send} label="دوباره بفرست" />
      ) : revealed ? (
        <div className="grades" role="group" aria-label="چقدر یادتان بود؟">
          {GRADES.map(([value, label]) => (
            <button
              key={value}
              className={value === suggested ? "suggested" : undefined}
              disabled={busy}
              onClick={() => grade(value)}
            >
              {label}
              <kbd>{number(value)}</kbd>
            </button>
          ))}
        </div>
      ) : choices.length > 0 ? (
        <div className={`choices domain-${item.domain}`} role="group" aria-label="گزینه‌ها">
          {choices.map((choice, index) => (
            <button key={choice} disabled={busy} onClick={() => void reveal(choice)}>
              <kbd>{number(index + 1)}</kbd>
              <bdi>{choice}</bdi>
            </button>
          ))}
        </div>
      ) : (
        <AnswerForm item={item} busy={busy} onSubmit={reveal} />
      )}
      <p className="remaining">{number(remaining)} کارت برای امروز مانده</p>
    </>
  );
}

function Revealed({ item, typed, correct }: { item: Item; typed: string; correct: boolean | null }) {
  return (
    <div className="revealed" aria-live="polite">
      {typed.trim() && (
        <div>
          <span className="label">
            پاسخ شما{correct !== null && (correct ? "، درست" : "، با پاسخ یکی نیست")}
          </span>
          <p className="typed" dir="auto">
            {typed}
          </p>
        </div>
      )}
      <div>
        {typed.trim() && <span className="label">پاسخ</span>}
        <p className="answer" dir="auto">
          {item.answer}
        </p>
      </div>
      {item.explanation && (
        <p className="explanation" dir="auto">
          {item.explanation}
        </p>
      )}
      {item.document_id !== null && item.source_page !== null && (
        <Source
          documentId={item.document_id}
          page={item.source_page}
          quote={item.source_quote ?? ""}
        />
      )}
    </div>
  );
}

function AnswerForm(props: {
  item: Item;
  busy: boolean;
  onSubmit: (typed: string) => Promise<void>;
}) {
  const [text, setText] = useState("");
  const { question_type: type } = props.item;
  const multiline = type === "recall" || type === "code_output";
  const field = {
    value: text,
    onChange: (e: { target: { value: string } }) => setText(e.target.value),
    dir: "auto" as const,
    maxLength: 5000,
    "aria-label": "پاسخ شما",
    placeholder: type === "recall" ? "پاسخ خود را بنویسید (اختیاری)" : "پاسخ شما",
    // An explained answer is optional, so there the space key keeps revealing.
    autoFocus: type !== "recall",
    autoComplete: "off",
    spellCheck: false,
  };

  function submit(event: FormEvent) {
    event.preventDefault();
    void props.onSubmit(text);
  }

  return (
    <form className={`answer-form domain-${props.item.domain}`} onSubmit={submit}>
      {multiline ? (
        <textarea
          rows={2}
          {...field}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit(e);
          }}
        />
      ) : (
        <input {...field} />
      )}
      <button className="primary" disabled={props.busy}>
        {text.trim() && type !== "recall" ? "بررسی پاسخ" : "نشان دادن پاسخ"}
      </button>
    </form>
  );
}

function shuffled<T>(values: T[]): T[] {
  const result = [...values];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [result[i], result[j]] = [result[j]!, result[i]!];
  }
  return result;
}

/** Milliseconds since mount, not counting time the tab was hidden. */
function useStudyTime(): () => number {
  const visibleSince = useRef<number | null>(null);
  const total = useRef(0);

  const read = useCallback(
    () =>
      Math.round(
        total.current +
          (visibleSince.current === null ? 0 : performance.now() - visibleSince.current),
      ),
    [],
  );

  useEffect(() => {
    const update = () => {
      total.current = read();
      visibleSince.current = document.hidden ? null : performance.now();
    };
    update();
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, [read]);

  return read;
}
