import { useState, type FormEvent } from "react";
import {
  api,
  type Draft,
  type DraftContent,
  type JobDetail,
  type QuestionType,
  type RejectionReason,
} from "./api";
import { PageView } from "./Source";
import { errorText, number } from "./text";

const TYPES: Record<QuestionType, string> = {
  recall: "تشریحی",
  cloze: "جای‌خالی",
  multiple_choice: "چهارگزینه‌ای",
  code_output: "خروجی کد",
  expression: "عبارت ریاضی",
};
const VERIFICATION: Record<Draft["verification"], string> = {
  found: "نقل‌قول در صفحه پیدا شد. درستی پاسخ را خودتان بسنجید.",
  not_found: "این نقل‌قول در صفحه پیدا نشد؛ شاید ساختگی باشد.",
  unchecked: "متن این صفحه قابل خواندن نیست. نقل‌قول را با تصویر مقایسه کنید.",
};
const PROBLEMS: Record<string, string> = {
  empty: "سؤال یا پاسخ خالی است.",
  type_not_allowed: "این نوع سؤال برای این حوزه نیست.",
  answer_not_in_choices: "پاسخ بین گزینه‌ها نیست.",
  bad_choices: "گزینه‌ها کم، زیاد یا تکراری‌اند.",
  no_blank: "جای خالی ندارد. به‌جای بخش حذف‌شده […] بگذارید.",
  answer_in_prompt: "پاسخ در خود سؤال آمده است.",
  not_an_expression: "پاسخ یک عبارت ریاضی قابل محاسبه نیست.",
};
const REASONS: Record<RejectionReason, string> = {
  wrong: "غلط است",
  not_in_source: "از منبع برنمی‌آید",
  unclear: "مبهم است",
  useless: "ارزش یادگیری ندارد",
};

export function DraftReview({ detail, reload }: { detail: JobDetail; reload: () => Promise<void> }) {
  const { job, drafts, edges } = detail;
  const pending = drafts.filter((d) => d.status === "pending");
  const rejected = drafts.filter((d) => d.status === "rejected");
  const approved = drafts.filter((d) => d.status === "approved");
  const found = pending.filter((d) => d.verification === "found" && d.problem === null);
  const [openId, setOpenId] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const current = drafts.find((d) => d.id === openId) ?? pending[0];

  /** Runs one decision, then shows the next question. */
  async function act(action: () => Promise<unknown>, stay = false) {
    setBusy(true);
    setError(null);
    try {
      await action();
      await reload();
      if (!stay) setOpenId(null);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  function approveAll() {
    const question = `${number(found.length)} سؤال بدون بررسی تک‌تک اضافه شود؟ نقل‌قول آن‌ها در منبع هست، ولی درستی پاسخ‌ها بررسی نشده است.`;
    if (confirm(question)) void act(() => api.approveFound(job.id));
  }

  return (
    <>
      <div className="review-head">
        <h1>{pending.length > 0 ? `${number(pending.length)} سؤال منتظر تأیید` : "بررسی تمام شد"}</h1>
        <p>
          {number(approved.length)} سؤال به دسته‌ی «<bdi>{detail.deck_name}</bdi>» اضافه شده و{" "}
          {number(rejected.length)} سؤال رد شده است.
          {job.malformed > 0 && ` ${number(job.malformed)} مورد ناقص بود و کنار گذاشته شد.`}{" "}
          {approved.length > 0 && <a href={`#review/${detail.deck_id}`}>شروع مرور</a>}
        </p>
        {found.length > 1 && (
          <button className="outline" disabled={busy} onClick={approveAll}>
            تأیید گروهی {number(found.length)} سؤال
          </button>
        )}
      </div>
      {error ? (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      ) : null}
      {current && (
        <div className="draft">
          <DraftCard
            key={`${current.id}-${current.status}`}
            draft={current}
            busy={busy}
            onApprove={() => act(() => api.approveDraft(current.id))}
            onReject={(reason) => act(() => api.rejectDraft(current.id, reason))}
            onEdit={(content) =>
              act(async () => {
                await api.editDraft(current.id, content);
                setOpenId(current.id);
              }, true)
            }
          />
          <aside className="card">
            <h2>منبع: صفحه‌ی {number(current.source_page)}</h2>
            <p className={current.verification === "found" ? undefined : "note"}>
              {VERIFICATION[current.verification]}
            </p>
            {current.source_quote && <blockquote dir="auto">{current.source_quote}</blockquote>}
            <PageView documentId={job.document_id} page={current.source_page} />
          </aside>
        </div>
      )}
      {edges.length > 0 && (
        <section className="card">
          <h2>پیش‌نیازها</h2>
          <p>مدل این ترتیب را پیشنهاد کرده است. هر کدام را که درست نیست حذف کنید.</p>
          <ul className="plain">
            {edges.map((edge) => (
              <li key={`${edge.prerequisite_id}-${edge.concept_id}`}>
                اول «<bdi>{edge.prerequisite}</bdi>»، بعد «<bdi>{edge.concept}</bdi>»{" "}
                <button
                  className="link"
                  disabled={busy}
                  aria-label={`حذف پیش‌نیاز ${edge.prerequisite} برای ${edge.concept}`}
                  onClick={() => void act(() => api.deleteEdge(edge), true)}
                >
                  حذف
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {rejected.length > 0 && (
        <details className="card">
          <summary>سؤال‌های ردشده ({number(rejected.length)})</summary>
          <ul className="plain">
            {rejected.map((draft) => (
              <li key={draft.id}>
                <bdi>{draft.prompt}</bdi> <span className="muted">{whyRejected(draft)}</span>{" "}
                <button
                  className="link"
                  onClick={() => {
                    setOpenId(draft.id);
                    scrollTo({ top: 0 });
                  }}
                >
                  بررسی دوباره
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

function whyRejected(draft: Draft): string {
  if (draft.rejection_reason) return REASONS[draft.rejection_reason as RejectionReason];
  if (draft.problem) return PROBLEMS[draft.problem] ?? draft.problem;
  return VERIFICATION[draft.verification];
}

function DraftCard(props: {
  draft: Draft;
  busy: boolean;
  onApprove: () => Promise<void>;
  onReject: (reason: RejectionReason) => Promise<void>;
  onEdit: (content: DraftContent) => Promise<void>;
}) {
  const { draft, busy } = props;
  const [mode, setMode] = useState<"view" | "edit" | "reject">("view");
  if (mode === "edit")
    return (
      <EditForm
        draft={draft}
        busy={busy}
        onCancel={() => setMode("view")}
        onSave={async (content) => {
          await props.onEdit(content);
          setMode("view");
        }}
      />
    );
  return (
    <section className="card">
      <p className="muted">
        {TYPES[draft.question_type]}
        {draft.concept && (
          <>
            ، مفهوم «<bdi>{draft.concept}</bdi>»
          </>
        )}
        {draft.edited && "، ویرایش‌شده"}
      </p>
      <p className="draft-text" dir="auto">
        {draft.prompt}
      </p>
      {draft.choices.length > 0 ? (
        <ul className="draft-choices">
          {draft.choices.map((choice) => (
            <li key={choice} className={choice === draft.answer ? "right" : undefined} dir="auto">
              {choice}
              {choice === draft.answer && <span className="tag">پاسخ</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="draft-text answer" dir="auto">
          {draft.answer}
        </p>
      )}
      {draft.accepted_answers.length > 0 && (
        <p>
          این‌ها هم درست‌اند: <bdi>{draft.accepted_answers.join("، ")}</bdi>
        </p>
      )}
      {draft.explanation && (
        <p className="muted" dir="auto">
          {draft.explanation}
        </p>
      )}
      {draft.problem && <p className="note">{PROBLEMS[draft.problem] ?? draft.problem}</p>}
      {draft.status !== "approved" &&
        (mode === "reject" ? (
          <div className="actions" role="group" aria-label="چرا رد می‌کنید؟">
            {Object.entries(REASONS).map(([reason, label]) => (
              <button
                key={reason}
                className="secondary"
                disabled={busy}
                onClick={() => void props.onReject(reason as RejectionReason)}
              >
                {label}
              </button>
            ))}
            <button className="link" onClick={() => setMode("view")}>
              انصراف
            </button>
          </div>
        ) : (
          <div className="actions">
            <button
              className="primary"
              disabled={busy || draft.problem !== null}
              onClick={() => void props.onApprove()}
            >
              تأیید
            </button>
            <button className="secondary" disabled={busy} onClick={() => setMode("edit")}>
              ویرایش
            </button>
            <button className="secondary" disabled={busy} onClick={() => setMode("reject")}>
              رد
            </button>
          </div>
        ))}
    </section>
  );
}

const lines = (text: string) => text.split("\n").filter((line) => line.trim());

function EditForm(props: {
  draft: Draft;
  busy: boolean;
  onSave: (content: DraftContent) => Promise<void>;
  onCancel: () => void;
}) {
  const { draft } = props;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").replaceAll("\r\n", "\n");
    void props.onSave({
      prompt: text("prompt"),
      answer: text("answer"),
      choices: lines(text("choices")),
      accepted_answers: lines(text("accepted_answers")),
      explanation: text("explanation"),
    });
  }

  const area = (name: keyof DraftContent, value: string, rows: number) => (
    <textarea name={name} defaultValue={value} rows={rows} dir="auto" maxLength={5000} />
  );
  return (
    <form className="card" onSubmit={submit}>
      <label>
        سؤال
        {area("prompt", draft.prompt, 4)}
      </label>
      <label>
        پاسخ
        {area("answer", draft.answer, 2)}
      </label>
      {draft.question_type === "multiple_choice" && (
        <label>
          گزینه‌ها، هر کدام در یک خط
          {area("choices", draft.choices.join("\n"), 5)}
        </label>
      )}
      <label>
        پاسخ‌های درست دیگر، هر کدام در یک خط
        {area("accepted_answers", draft.accepted_answers.join("\n"), 2)}
      </label>
      <label>
        توضیح
        {area("explanation", draft.explanation, 3)}
      </label>
      <div className="actions">
        <button className="primary" disabled={props.busy}>
          ذخیره
        </button>
        <button type="button" className="secondary" onClick={props.onCancel}>
          انصراف
        </button>
      </div>
    </form>
  );
}
