import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Answer, type Grade, type Item, type Queue } from "./api";
import { MemoryRail } from "./MemoryRail";
import { duration, errorText, number } from "./text";

const GRADES: [Grade, string, string][] = [
  [1, "یادم نبود", "again"],
  [2, "سخت بود", "hard"],
  [3, "خوب", "good"],
  [4, "آسان", "easy"],
];
const REASONS = { probe: "آزمون یادآوری ۳۰روزه", due: "موعد مرور", new: "کارت تازه" };
const MAX_DURATION_MS = 10 * 60_000;

export function ReviewPage({ deckId }: { deckId: number | null }) {
  const [queue, setQueue] = useState<Queue | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [lastDelay, setLastDelay] = useState<number | null>(null);
  // Changes on every load, so an item that comes straight back starts face down.
  const [turn, setTurn] = useState(0);

  const load = useCallback(async () => {
    try {
      setQueue(await api.queue(deckId));
      setTurn((n) => n + 1);
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [deckId]);

  useEffect(() => void load(), [load]);

  // Bring back a card that is due in a few minutes without a page reload.
  const waitingFor = queue && !queue.item ? queue.next_due_at : null;
  useEffect(() => {
    if (!waitingFor) return;
    const delay = Math.max(1000, Date.parse(waitingFor) - Date.now() + 500);
    // Browsers overflow on timeouts beyond 24.8 days; a day is far enough.
    const timer = setTimeout(load, Math.min(delay, 86_400_000));
    return () => clearTimeout(timer);
  }, [waitingFor, load, turn]);

  if (!queue) {
    return error ? <LoadError error={error} retry={load} /> : null;
  }
  const remaining = queue.due + queue.new_left_today;
  return (
    <div className="review">
      {queue.item && queue.reason ? (
        <Card
          key={turn}
          item={queue.item}
          reason={queue.reason}
          remaining={remaining}
          onDone={(delay) => {
            if (delay !== null) setLastDelay(delay);
            return load();
          }}
        />
      ) : (
        <Finished queue={queue} />
      )}
      {error ? <LoadError error={error} retry={load} /> : null}
      <MemoryRail delayMs={lastDelay} />
    </div>
  );
}

interface CardProps {
  item: Item;
  reason: keyof typeof REASONS;
  remaining: number;
  onDone: (delayMs: number | null) => Promise<void>;
}

function Card({ item, reason, remaining, onDone }: CardProps) {
  const [revealed, setRevealed] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const readStudyTime = useStudyTime();
  // Kept across retries: the server then knows it is the same answer.
  const answer = useRef<Answer | null>(null);

  const send = useCallback(async () => {
    if (!answer.current) return;
    setSending(true);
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
      setSending(false);
    }
  }, [item.id, reason, onDone]);

  const grade = useCallback(
    (value: Grade) => {
      if (answer.current) return;
      answer.current = {
        client_event_id: crypto.randomUUID(),
        grade: value,
        duration_ms: Math.min(MAX_DURATION_MS, readStudyTime()),
      };
      void send();
    },
    [readStudyTime, send],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.target instanceof HTMLElement && event.target.closest("a, input, select")) return;
      if (!revealed && (event.key === " " || event.key === "Enter")) {
        event.preventDefault();
        setRevealed(true);
      } else if (revealed) {
        // Persian keyboards send ۱ to ۴.
        const index = Math.max("1234".indexOf(event.key), "۱۲۳۴".indexOf(event.key));
        const choice = GRADES[index];
        if (choice) grade(choice[0]);
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [revealed, grade]);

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
        {revealed && (
          <p className="answer" dir="auto" aria-live="polite">
            {item.answer}
          </p>
        )}
      </article>
      {error ? (
        <LoadError error={error} retry={send} label="دوباره بفرست" />
      ) : revealed ? (
        <div className="grades" role="group" aria-label="چقدر یادتان بود؟">
          {GRADES.map(([value, label, name]) => (
            <button key={value} className={name} disabled={sending} onClick={() => grade(value)}>
              {label}
              <kbd>{number(value)}</kbd>
            </button>
          ))}
        </div>
      ) : (
        <button className="primary reveal" onClick={() => setRevealed(true)}>
          نشان دادن پاسخ
        </button>
      )}
      <p className="remaining">{number(remaining)} کارت برای امروز مانده</p>
    </>
  );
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

function Finished({ queue }: { queue: Queue }) {
  const wait = queue.next_due_at ? Date.parse(queue.next_due_at) - Date.now() : null;
  if (wait === null && queue.reviewed_today === 0) {
    return (
      <section className="card empty">
        <h1>هنوز کارتی ندارید</h1>
        <p>یک فایل CSV یا خروجی متنی Anki وارد کنید تا مرور شروع شود.</p>
        <a className="primary" href="#library">
          وارد کردن کارت
        </a>
      </section>
    );
  }
  return (
    <section className="card empty">
      <h1>فعلاً کارتی برای مرور نیست</h1>
      <p>
        امروز {number(queue.reviewed_today)} مرور انجام دادید.
        {wait !== null && ` کارت بعدی ${duration(Math.max(0, wait))} دیگر می‌آید.`}
      </p>
    </section>
  );
}

export function LoadError(props: { error: unknown; retry: () => unknown; label?: string }) {
  return (
    <div className="error" role="alert">
      <p>{errorText(props.error)}</p>
      <button onClick={() => void props.retry()}>{props.label ?? "تلاش دوباره"}</button>
    </div>
  );
}
