import { useEffect, useState } from "react";
import { number } from "./text";

/** Where a question came from: the quote, and the page itself on demand. */
export function Source(props: {
  documentId: number;
  page: number;
  quote: string;
  open?: boolean;
}) {
  const [open, setOpen] = useState(props.open ?? false);
  return (
    <details className="source" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>منبع: صفحه‌ی {number(props.page)}</summary>
      {props.quote && <blockquote dir="auto">{props.quote}</blockquote>}
      {open && <PageView documentId={props.documentId} page={props.page} />}
    </details>
  );
}

export function PageView({ documentId, page }: { documentId: number; page: number }) {
  const [view, setView] = useState<{ image: string } | { text: string } | "failed" | null>(null);
  useEffect(() => {
    let image: string | null = null;
    let current = true;
    setView(null);
    fetch(`/api/documents/${documentId}/pages/${page}`)
      .then(async (response) => {
        if (!response.ok) throw new Error();
        const blob = await response.blob();
        if (!current) return;
        if (blob.type.startsWith("image/")) setView({ image: (image = URL.createObjectURL(blob)) });
        else setView({ text: await blob.text() });
      })
      .catch(() => current && setView("failed"));
    return () => {
      current = false;
      if (image) URL.revokeObjectURL(image);
    };
  }, [documentId, page]);

  if (view === null) return <p className="muted">در حال آوردن صفحه…</p>;
  if (view === "failed") return <p className="muted">صفحه نشان داده نشد.</p>;
  if ("text" in view)
    return (
      <p className="page-text" dir="auto">
        {view.text}
      </p>
    );
  return <img className="page-image" src={view.image} alt={`صفحه‌ی ${number(page)}`} />;
}
