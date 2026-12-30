import { useState, type FormEvent } from "react";
import type { Deck, Domain } from "./api";
import { DOMAINS, errorText } from "./text";

/** Pick a file and the deck its cards belong to. */
export function UploadForm(props: {
  decks: Deck[];
  accept: string;
  submit: string;
  submitting: string;
  onSubmit: (file: File, deckName: string, domain: Domain) => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [domain, setDomain] = useState<Domain>("language");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  // The domain belongs to the deck, so an existing deck keeps its own.
  const existing = props.decks.find((deck) => deck.name === name.trim());

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const file = new FormData(form).get("file");
    if (!(file instanceof File)) return;
    setBusy(true);
    setError(null);
    try {
      await props.onSubmit(file, name, existing?.domain ?? domain);
      form.reset();
      setName("");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        فایل
        <input type="file" name="file" accept={props.accept} required />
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
          autoComplete="off"
          required
        />
        <datalist id="deck-names">
          {props.decks.map((deck) => (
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
        {busy ? props.submitting : props.submit}
      </button>
      {error ? (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      ) : null}
    </form>
  );
}
