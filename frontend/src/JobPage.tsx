import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError, type JobDetail } from "./api";
import { DraftReview } from "./DraftReview";
import { LoadError } from "./LoadError";
import { errorText, number, pages, usd } from "./text";
import { useLoad } from "./useLoad";

const POLL_MS = 2_000;

/** One set of generated questions, from the request to the last decision. */
export function JobPage({ jobId }: { jobId: number }) {
  const { data, error, reload } = useLoad(useCallback(() => api.job(jobId), [jobId]));

  const running = data?.job.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(reload, POLL_MS);
    return () => clearInterval(timer);
  }, [running, reload]);

  if (!data) return error ? <LoadError error={error} retry={reload} /> : null;
  const { job } = data;
  return (
    <div className={job.status === "done" ? "stack wide" : "stack"}>
      <p className="crumb">
        <a href={`#documents/${job.document_id}`}>
          <bdi>{data.filename}</bdi>
        </a>
        ، {pages(job.first_page, job.last_page)}
        {job.cost_usd !== null && `، ${usd(job.cost_usd)}`}
      </p>
      {error ? <LoadError error={error} retry={reload} /> : null}
      {job.status === "waiting" && <ManualSteps detail={data} onDone={reload} />}
      {job.status === "running" && (
        <section className="card" role="status">
          <h1>در حال ساختن سؤال‌ها…</h1>
          <p>چند دقیقه طول می‌کشد. می‌توانید این صفحه را ببندید و بعداً برگردید.</p>
        </section>
      )}
      {job.status === "failed" && (
        <section className="card">
          <h1>سؤالی ساخته نشد</h1>
          <p>{errorText(new ApiError(job.error ?? ""))}</p>
          <a className="primary" href={`#documents/${job.document_id}`}>
            برگشت به فایل
          </a>
        </section>
      )}
      {job.status === "done" && <DraftReview detail={data} reload={reload} />}
    </div>
  );
}

function ManualSteps({ detail, onDone }: { detail: JobDetail; onDone: () => Promise<void> }) {
  const { job } = detail;
  const { data: text, error: loadError, reload } = useLoad(
    useCallback(() => api.jobRequest(job.id), [job.id]),
  );
  const [copied, setCopied] = useState(false);
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text ?? "");
      setCopied(true);
    } catch {
      // No clipboard permission: the text below can be copied by hand.
      document.querySelector<HTMLDetailsElement>("#request-text")!.open = true;
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.submitReply(job.id, reply);
      await onDone();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  if (loadError) return <LoadError error={loadError} retry={reload} />;
  return (
    <section className="card">
      <h1>درخواست را به چت ببرید</h1>
      <ol className="steps">
        {detail.kind === "pdf" && (
          <li>
            <p>این PDF را در چت پیوست کنید. فقط همین صفحه‌ها در آن است.</p>
            <a className="secondary" href={`/api/jobs/${job.id}/pages.pdf`} download>
              دانلود {pages(job.first_page, job.last_page)}
            </a>
          </li>
        )}
        <li>
          <p>
            متن درخواست را کپی کنید و در چت بفرستید.
            {detail.kind !== "pdf" && " متن صفحه‌ها داخل آن است."}
          </p>
          <button className="secondary" disabled={text === null} onClick={() => void copy()}>
            {copied ? "کپی شد" : "کپی درخواست"}
          </button>
          <details id="request-text">
            <summary>دیدن متن درخواست</summary>
            <pre dir="ltr">{text}</pre>
          </details>
        </li>
        <li>
          <p>پاسخ چت را کامل اینجا بگذارید.</p>
          <form onSubmit={submit}>
            <textarea
              rows={6}
              dir="ltr"
              spellCheck={false}
              aria-label="پاسخ چت"
              value={reply}
              onChange={(e) => setReply(e.target.value)}
              required
            />
            <button className="primary" disabled={busy}>
              {busy ? "در حال بررسی…" : "بررسی پاسخ"}
            </button>
          </form>
          {error ? (
            <p className="error" role="alert">
              {errorText(error)}
            </p>
          ) : null}
        </li>
      </ol>
      <p className="muted">اگر پاسخ چت نیمه‌کاره ماند، با کمتر از {number(job.question_count)} سؤال شروع کنید.</p>
    </section>
  );
}
