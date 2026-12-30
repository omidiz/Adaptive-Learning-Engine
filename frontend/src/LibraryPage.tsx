import { useState } from "react";
import { api, type ImportResult } from "./api";
import { LoadError } from "./LoadError";
import { DOMAINS, number, rowReason } from "./text";
import { UploadForm } from "./UploadForm";
import { useLoad } from "./useLoad";

const SHOWN_SKIPPED = 20;

export function LibraryPage() {
  const { data: decks, error, reload } = useLoad(api.decks);
  const [result, setResult] = useState<ImportResult | null>(null);

  return (
    <div className="stack">
      <section className="card">
        <h1>وارد کردن کارت</h1>
        <p>
          فایل CSV با دو ستون سؤال و پاسخ، یا خروجی «<bdi>Notes in Plain Text</bdi>» از Anki. ورود
          دوباره‌ی همان فایل کارت تکراری نمی‌سازد. برای ساختن سؤال از کتاب و جزوه به{" "}
          <a href="#documents">فایل‌ها</a> بروید.
        </p>
        <UploadForm
          decks={decks ?? []}
          accept=".csv,.tsv,.txt"
          submit="وارد کردن"
          submitting="در حال وارد کردن…"
          onSubmit={async (file, deckName, domain) => {
            setResult(null);
            setResult(await api.importFile(file, deckName, domain));
            await reload();
          }}
        />
        {result && <ImportSummary result={result} />}
      </section>
      {error ? <LoadError error={error} retry={reload} /> : null}
      {decks && decks.length > 0 && (
        <section>
          <h2>دسته‌ها</h2>
          <ul className="rows">
            {decks.map((deck) => (
              <li key={deck.id}>
                <a href={`#review/${deck.id}`}>
                  <strong>
                    <bdi>{deck.name}</bdi>
                  </strong>
                  <span>{DOMAINS[deck.domain]}</span>
                  <span>
                    {number(deck.items)} کارت، {number(deck.started)} شروع‌شده
                  </span>
                  {deck.due > 0 && <em>{number(deck.due)} آماده‌ی مرور</em>}
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function ImportSummary({ result }: { result: ImportResult }) {
  return (
    <div className="summary" role="status">
      <p>
        {number(result.imported)} کارت به «<bdi>{result.deck_name}</bdi>» اضافه شد.
        {result.duplicates > 0 && ` ${number(result.duplicates)} کارت از قبل بود.`}{" "}
        <a href={`#review/${result.deck_id}`}>شروع مرور</a>
      </p>
      {result.skipped.length > 0 && (
        <details>
          <summary>{number(result.skipped.length)} ردیف وارد نشد</summary>
          <ul>
            {result.skipped.slice(0, SHOWN_SKIPPED).map((row, index) => (
              <li key={index}>
                خط {number(row.line)}: {rowReason(row.reason)}
              </li>
            ))}
            {result.skipped.length > SHOWN_SKIPPED && (
              <li>و {number(result.skipped.length - SHOWN_SKIPPED)} ردیف دیگر</li>
            )}
          </ul>
        </details>
      )}
    </div>
  );
}
