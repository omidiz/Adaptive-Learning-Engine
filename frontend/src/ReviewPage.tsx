import { useCallback, useEffect, useState } from "react";
import { api, type Queue } from "./api";
import { Card } from "./Card";
import { LoadError } from "./LoadError";
import { MemoryRail } from "./MemoryRail";
import { duration, number } from "./text";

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
