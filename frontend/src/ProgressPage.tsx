import { useCallback, useEffect, useState } from "react";
import { api, type DayCount, type Progress } from "./api";
import { LoadError } from "./ReviewPage";
import { day, number, percent } from "./text";

export function ProgressPage() {
  const [data, setData] = useState<Progress | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(async () => {
    try {
      setData(await api.progress());
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => void load(), [load]);

  if (error) return <LoadError error={error} retry={load} />;
  if (!data) return null;
  const arms = Object.values(data.experiment_items);
  return (
    <div className="progress">
      <CalibrationCard calibration={data.calibration} />
      <section className="card">
        <h2>مرورهای ۳۰ روز گذشته</h2>
        <p>
          {number(data.started)} کارت از {number(data.items)} کارت را شروع کرده‌اید و در کل{" "}
          {number(data.reviews)} مرور ثبت شده است.
        </p>
        <DayBars days={data.history} unit="مرور" />
      </section>
      <section className="card">
        <h2>کارت‌های ۱۴ روز آینده</h2>
        <p>فقط کارت‌هایی که شروع کرده‌اید. کارت‌های عقب‌افتاده در امروز آمده‌اند.</p>
        <DayBars days={data.forecast} unit="کارت" />
      </section>
      {arms.length > 0 && (
        <section className="card">
          <h2>آزمایش زمان‌بندی</h2>
          <p>
            {number(arms.reduce((a, b) => a + b, 0))} کارت به‌طور تصادفی بین دو روش زمان‌بندی، FSRS و
            SM-2، تقسیم شده‌اند. روش هر کارت و نتیجه‌ی میانی نشان داده نمی‌شود تا روی نمره‌دهی شما
            اثر نگذارد.
          </p>
          <p>
            هر کارت یک بار، حدود ۳۰ روز پس از اولین مرور، آزموده می‌شود تا دو روش مقایسه شوند. تا
            الان {number(data.probes_answered)} آزمون انجام داده‌اید. این آزمون‌ها فقط تا یک هفته پس
            از موعد پرسیده می‌شوند، پس در آن روزها برنامه را باز کنید.
          </p>
        </section>
      )}
    </div>
  );
}

function CalibrationCard({ calibration: c }: { calibration: Progress["calibration"] }) {
  if (
    c.predicted === null ||
    c.actual === null ||
    c.actual_low === null ||
    c.actual_high === null
  ) {
    return (
      <section className="card">
        <h1>هنوز نمی‌شود گفت پیش‌بینی‌ها چقدر دقیق‌اند</h1>
        <p>
          {number(c.reviews)} مرور از {number(c.required)} مرور لازم ثبت شده است. فقط مرورهایی شمرده
          می‌شوند که دست‌کم یک روز از دیدن قبلی کارت گذشته و سیستم برایشان پیش‌بینی داشته باشد.
        </p>
      </section>
    );
  }
  return (
    <section className="card">
      <h1>
        سیستم گفت {percent(c.predicted)} یادتان می‌ماند؛ {percent(c.actual)} یادتان ماند
      </h1>
      <p>
        بر پایه‌ی {number(c.reviews)} مرور. با این تعداد، یادآوری واقعی شما به احتمال ۹۵٪ بین{" "}
        {percent(c.actual_low)} و {percent(c.actual_high)} است.
      </p>
    </section>
  );
}

function DayBars({ days, unit }: { days: DayCount[]; unit: string }) {
  const max = Math.max(...days.map((d) => d.count));
  if (max === 0) return <p className="muted">چیزی برای نمایش نیست.</p>;
  const describe = (d: DayCount) => {
    const base = `${day(d.day)}: ${number(d.count)} ${unit}`;
    return d.correct !== null && d.count > 0
      ? `${base}، ${percent(d.correct / d.count)} درست`
      : base;
  };
  return (
    <figure className="bars">
      <div className="bars-plot" aria-hidden="true">
        <span className="bars-max">{number(max)}</span>
        {days.map((d) => (
          <div key={d.day} className="bars-day" data-tip={describe(d)}>
            {d.count > 0 && <span style={{ height: `${(100 * d.count) / max}%` }} />}
          </div>
        ))}
      </div>
      <div className="bars-axis" aria-hidden="true">
        <span>{day(days[0]!.day)}</span>
        <span>{day(days.at(-1)!.day)}</span>
      </div>
      <details>
        <summary>نمایش به‌صورت فهرست</summary>
        <ul>
          {days
            .filter((d) => d.count > 0)
            .map((d) => (
              <li key={d.day}>{describe(d)}</li>
            ))}
        </ul>
      </details>
    </figure>
  );
}
