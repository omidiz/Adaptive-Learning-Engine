import { useCallback, useState, type FormEvent } from "react";
import {
  api,
  type Estimate,
  type GenerationOptions,
  type Job,
  type PageRange,
  type SourceDocument,
} from "./api";
import { LoadError } from "./LoadError";
import { DOMAINS, errorText, number, pages, usd } from "./text";
import { useLoad } from "./useLoad";

const STATUS: Record<Job["status"], string> = {
  waiting: "منتظر پاسخ چت",
  running: "در حال ساخت",
  done: "بررسی‌شده",
  failed: "ناموفق",
};

export function DocumentPage({ documentId }: { documentId: number }) {
  const { data, error, reload } = useLoad(
    useCallback(
      async () => ({
        document: await api.document(documentId),
        jobs: await api.jobs(documentId),
        options: await api.generationOptions(),
        quality: await api.quality(),
      }),
      [documentId],
    ),
  );
  if (error) return <LoadError error={error} retry={reload} />;
  if (!data) return null;
  const { document, jobs, options } = data;
  const experimental = data.quality.find((q) => q.domain === document.domain)?.experimental;

  async function remove() {
    const question = `«${document.filename}» و سؤال‌های تأییدنشده‌اش حذف شوند؟ کارت‌های تأییدشده می‌مانند.`;
    if (!confirm(question)) return;
    await api.deleteDocument(documentId);
    location.hash = "#documents";
  }

  return (
    <div className="stack">
      <section className="card">
        <h1>
          <bdi>{document.filename}</bdi>
        </h1>
        <p>
          {number(document.pages)} صفحه، دسته‌ی «<bdi>{document.deck_name}</bdi>»،{" "}
          {DOMAINS[document.domain]}{" "}
          {experimental && <span className="tag">آزمایشی</span>}
        </p>
        <Limits document={document} />
        <GenerateForm document={document} options={options} />
      </section>
      {jobs.length > 0 && (
        <section>
          <h2>سؤال‌های ساخته‌شده</h2>
          <ul className="rows">
            {jobs.map((job) => (
              <li key={job.id}>
                <a href={`#documents/${documentId}/${job.id}`}>
                  <strong>{pages(job.first_page, job.last_page)}</strong>
                  <em>
                    {job.pending > 0 ? `${number(job.pending)} سؤال منتظر تأیید` : STATUS[job.status]}
                  </em>
                  <span>حداکثر {number(job.question_count)} سؤال</span>
                  {job.cost_usd !== null && <span>{usd(job.cost_usd)}</span>}
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
      <button className="quiet" onClick={() => void remove()}>
        حذف فایل
      </button>
    </div>
  );
}

function Limits({ document }: { document: SourceDocument }) {
  if (document.kind === "pdf" && document.pages_without_text > 0)
    return (
      <p className="note">
        {number(document.pages_without_text)} صفحه متن قابل‌انتخاب ندارد و احتمالاً اسکن است. نقل‌قول
        این صفحه‌ها خودکار بررسی نمی‌شود؛ سؤال‌هایشان را باید تک‌تک با تصویر صفحه مقایسه کنید.
      </p>
    );
  if (document.kind === "word" || document.kind === "slides")
    return (
      <p className="note">
        تصویر و نمودار این فایل خوانده نمی‌شود. اگر مهم‌اند، از آن خروجی PDF بگیرید و همان را اضافه
        کنید.
      </p>
    );
  return null;
}

function GenerateForm(props: { document: SourceDocument; options: GenerationOptions }) {
  const { document, options } = props;
  const [range, setRange] = useState<PageRange>({
    first_page: 1,
    last_page: Math.min(document.pages, 10),
    question_count: 20,
  });
  const [mode, setMode] = useState<Job["mode"]>(options.api_available ? "api" : "manual");
  const [estimate, setEstimate] = useState<Estimate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const field = (name: keyof PageRange, max: number, min = 1) => ({
    type: "number",
    inputMode: "numeric" as const,
    required: true,
    min,
    max,
    value: Number.isNaN(range[name]) ? "" : range[name],
    onChange: (e: { target: { valueAsNumber: number } }) => {
      setRange({ ...range, [name]: e.target.valueAsNumber });
      setEstimate(null);
    },
  });

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const job = await api.createJob(document.id, range, mode);
      location.hash = `#documents/${document.id}/${job.id}`;
    });
  }

  const last = Math.min(document.pages, (range.first_page || 1) + options.max_pages - 1);
  return (
    <form onSubmit={submit}>
      <div className="fields">
        <label>
          از صفحه‌ی
          <input {...field("first_page", document.pages)} />
        </label>
        <label>
          تا صفحه‌ی
          <input {...field("last_page", last, range.first_page || 1)} />
        </label>
        <label>
          حداکثر سؤال
          <input {...field("question_count", options.max_questions)} />
        </label>
      </div>
      <fieldset>
        <legend>سؤال‌ها را چه کسی بسازد؟</legend>
        <label className="option">
          <input
            type="radio"
            name="mode"
            checked={mode === "manual"}
            onChange={() => setMode("manual")}
          />
          <span>
            خودم با چت
            <small>
              متن درخواست را در claude.ai یا چت دیگری می‌گذارید و پاسخ را برمی‌گردانید. کلید نمی‌خواهد.
            </small>
          </span>
        </label>
        <label className="option">
          <input
            type="radio"
            name="mode"
            checked={mode === "api"}
            disabled={!options.api_available}
            onChange={() => setMode("api")}
          />
          <span>
            خودکار با API
            <small>
              {options.api_available ? (
                <>
                  این صفحه‌ها به Anthropic فرستاده می‌شوند (مدل <bdi>{options.model}</bdi>) و ممکن
                  است تا ۳۰ روز آنجا نگهداری شوند. هزینه از حساب API شما کم می‌شود.
                </>
              ) : (
                "کلید API تنظیم نشده است."
              )}
            </small>
          </span>
        </label>
      </fieldset>
      <div className="actions">
        <button className="primary" disabled={busy}>
          {mode === "api" ? "ساختن سؤال‌ها" : "آماده کردن درخواست"}
        </button>
        {mode === "api" && (
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              void run(async () => setEstimate(await api.estimate(document.id, range)))
            }
          >
            برآورد هزینه
          </button>
        )}
      </div>
      {estimate && (
        <p role="status">
          {number(estimate.input_tokens)} توکن ورودی.{" "}
          {estimate.low_usd !== null && estimate.high_usd !== null
            ? `هزینه‌ی تقریبی بین ${usd(estimate.low_usd)} و ${usd(estimate.high_usd)}.`
            : "قیمت این مدل در برنامه ثبت نشده است."}
        </p>
      )}
      {error ? (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      ) : null}
    </form>
  );
}
