import { useCallback } from "react";
import { api, type Quality } from "./api";
import { LoadError } from "./LoadError";
import { DOMAINS, number, percent } from "./text";
import { UploadForm } from "./UploadForm";
import { useLoad } from "./useLoad";

export function DocumentsPage() {
  const { data, error, reload } = useLoad(
    useCallback(
      async () => ({
        documents: await api.documents(),
        decks: await api.decks(),
        quality: await api.quality(),
      }),
      [],
    ),
  );

  return (
    <div className="stack">
      <section className="card">
        <h1>ساختن سؤال از فایل</h1>
        <p>
          کتاب، جزوه یا اسلاید خود را اضافه کنید: <bdi>PDF</bdi>، <bdi>Word</bdi>،{" "}
          <bdi>PowerPoint</bdi> یا متن. از هر سؤال ساخته‌شده،
          منبعش نشان داده می‌شود و فقط با تأیید شما به کارت‌ها اضافه می‌شود.
        </p>
        <UploadForm
          decks={data?.decks ?? []}
          accept=".pdf,.docx,.pptx,.txt,.md"
          submit="اضافه کردن فایل"
          submitting="در حال خواندن فایل…"
          onSubmit={async (file, deckName, domain) => {
            const document = await api.addDocument(file, deckName, domain);
            location.hash = `#documents/${document.id}`;
          }}
        />
      </section>
      {error ? <LoadError error={error} retry={reload} /> : null}
      {data && data.documents.length > 0 && (
        <section>
          <h2>فایل‌های شما</h2>
          <ul className="rows">
            {data.documents.map((document) => (
              <li key={document.id}>
                <a href={`#documents/${document.id}`}>
                  <strong>
                    <bdi>{document.filename}</bdi>
                  </strong>
                  <span>{number(document.pages)} صفحه</span>
                  <span>
                    <bdi>{document.deck_name}</bdi>
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
      {data && data.quality.some((q) => q.judged > 0) && <QualityCard quality={data.quality} />}
    </div>
  );
}

function QualityCard({ quality }: { quality: Quality[] }) {
  return (
    <section className="card">
      <h2>کیفیت سؤال‌های ساخته‌شده</h2>
      <p>
        سهم سؤال‌هایی که بدون ویرایش تأیید کرده‌اید. فقط سؤال‌هایی شمرده می‌شوند که تک‌تک بررسی
        کرده‌اید، نه آن‌هایی که گروهی تأیید شده‌اند. هر حوزه تا ۵۰ بررسی و ۹۰٪ درستی، آزمایشی است.
      </p>
      <ul className="plain">
        {quality.map((q) => (
          <li key={q.domain}>
            <strong>{DOMAINS[q.domain]}</strong>{" "}
            {q.judged === 0 || q.low === null || q.high === null
              ? "هنوز بررسی نشده"
              : `${percent(q.good / q.judged)} از ${number(q.judged)} سؤال (با اطمینان ۹۵٪ بین ${percent(q.low)} و ${percent(q.high)})`}
            {" "}
            {q.experimental ? <span className="tag">آزمایشی</span> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
