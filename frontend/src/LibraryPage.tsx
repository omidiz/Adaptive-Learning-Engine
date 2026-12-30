import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Deck, type Domain, type ImportResult } from "./api";
import { LoadError } from "./ReviewPage";
import { DOMAINS, errorText, number, rowReason } from "./text";

const SHOWN_SKIPPED = 20;

export function LibraryPage() {
  const [decks, setDecks] = useState<Deck[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    try {
      setDecks(await api.decks());
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => void load(), [load]);

  return (
    <div className="library">
      <ImportForm decks={decks ?? []} onImported={load} />
      {error ? <LoadError error={error} retry={load} /> : null}
      {decks && decks.length > 0 && (
        <section>
          <h2>دسته‌ها</h2>
          <ul className="decks">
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

function ImportForm({ decks, onImported }: { decks: Deck[]; onImported: () => Promise<void> }) {
  const [name, setName] = useState("");
  const [domain, setDomain] = useState<Domain>("language");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  // The domain belongs to the deck, so an existing deck keeps its own.
  const existing = decks.find((deck) => deck.name === name.trim());

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const file = new FormData(form).get("file");
    if (!(file instanceof File)) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api.importFile(file, name, existing?.domain ?? domain));
      form.reset();
      setName("");
      await onImported();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <h1>وارد کردن کارت</h1>
      <p>
        فایل CSV با دو ستون سؤال و پاسخ، یا خروجی «<bdi>Notes in Plain Text</bdi>» از Anki. ورود
        دوباره‌ی همان فایل کارت تکراری نمی‌سازد.
      </p>
      <form onSubmit={submit}>
        <label>
          فایل
          <input type="file" name="file" accept=".csv,.tsv,.txt" required />
        </label>
        <label>
          نام دسته
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            list="deck-names"
            maxLength={200}
            pattern=".*\S.*"
            dir="auto"
            required
          />
          <datalist id="deck-names">
            {decks.map((deck) => (
              <option key={deck.id} value={deck.name} />
            ))}
          </datalist>
        </label>
        <label>
          حوزه
          <select
            value={existing?.domain ?? domain}
            disabled={existing !== undefined}
            onChange={(e) => setDomain(e.target.value as Domain)}
          >
            {Object.entries(DOMAINS).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <button className="primary" disabled={busy}>
          {busy ? "در حال وارد کردن…" : "وارد کردن"}
        </button>
      </form>
      {error ? (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      ) : null}
      {result && <ImportSummary result={result} />}
    </section>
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
