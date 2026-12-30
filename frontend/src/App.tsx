import { useEffect, useState } from "react";
import { DocumentPage } from "./DocumentPage";
import { DocumentsPage } from "./DocumentsPage";
import { JobPage } from "./JobPage";
import { LibraryPage } from "./LibraryPage";
import { ProgressPage } from "./ProgressPage";
import { ReviewPage } from "./ReviewPage";

const PAGES = {
  review: "مرور",
  library: "کارت‌ها",
  documents: "فایل‌ها",
  progress: "پیشرفت",
} as const;
type Page = keyof typeof PAGES;

/**
 * The address says what is shown, so back and reload work: `#page`, `#review/<deck>`,
 * `#documents/<document>` or `#documents/<document>/<job>`.
 */
function readHash(): { page: Page; ids: number[] } {
  const [page = "", ...rest] = location.hash.slice(1).split("/");
  return {
    page: page in PAGES ? (page as Page) : "review",
    ids: rest.filter((id) => /^\d+$/.test(id)).map(Number),
  };
}

export function App() {
  const [{ page, ids }, setRoute] = useState(readHash);

  useEffect(() => {
    const update = () => setRoute(readHash());
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);

  useEffect(() => {
    document.title = PAGES[page];
  }, [page]);

  return (
    <>
      <nav className="tabs" aria-label="بخش‌ها">
        {Object.entries(PAGES).map(([key, label]) => (
          <a key={key} href={`#${key}`} aria-current={key === page ? "page" : undefined}>
            {label}
          </a>
        ))}
      </nav>
      <main>
        {page === "review" && <ReviewPage key={ids[0]} deckId={ids[0] ?? null} />}
        {page === "library" && <LibraryPage />}
        {page === "documents" &&
          (ids[1] !== undefined ? (
            <JobPage key={ids[1]} jobId={ids[1]} />
          ) : ids[0] !== undefined ? (
            <DocumentPage key={ids[0]} documentId={ids[0]} />
          ) : (
            <DocumentsPage />
          ))}
        {page === "progress" && <ProgressPage />}
      </main>
    </>
  );
}
