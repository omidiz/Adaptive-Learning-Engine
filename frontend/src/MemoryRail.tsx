import { duration } from "./text";

const MINUTE = 60_000;
const DAY = 1440 * MINUTE;
const MAX = 730 * DAY;
const TICKS: [number, string][] = [
  [10 * MINUTE, "۱۰ دقیقه"],
  [DAY, "۱ روز"],
  [7 * DAY, "۱ هفته"],
  [30 * DAY, "۱ ماه"],
  [365 * DAY, "۱ سال"],
];

/** Logarithmic: the step from a day to a week matters as much as from a month to half a year. */
function position(ms: number): string {
  const clamped = Math.min(MAX, Math.max(MINUTE, ms));
  return `${(100 * Math.log(clamped / MINUTE)) / Math.log(MAX / MINUTE)}%`;
}

/** Shows how far ahead the card just answered will come back. */
export function MemoryRail({ delayMs }: { delayMs: number | null }) {
  return (
    <div className="rail">
      <p role="status">
        {delayMs === null ? "" : `کارت قبلی ${duration(delayMs)} دیگر برمی‌گردد.`}
      </p>
      <div className="rail-line" aria-hidden="true">
        {TICKS.map(([ms, label]) => (
          <span key={label} className="rail-tick" style={{ insetInlineStart: position(ms) }}>
            {label}
          </span>
        ))}
        {delayMs !== null && (
          <span className="rail-card" style={{ insetInlineStart: position(delayMs) }} />
        )}
      </div>
    </div>
  );
}
