import { useEffect, useState } from "react";
import { LibraryPage } from "./LibraryPage";
import { ProgressPage } from "./ProgressPage";
import { ReviewPage } from "./ReviewPage";

const PAGES = { review: "مرور", library: "کارت‌ها", progress: "پیشرفت" } as const;
type Page = keyof typeof PAGES;

/** The address is `#page` or `#review/<deck id>`, so back and reload work. */
function readHash(): { page: Page; deckId: number | null } {
  const [page = "", deck] = location.hash.slice(1).split("/");
  return {
    page: page in PAGES ? (page as Page) : "review",
    deckId: deck && /^\d+$/.test(deck) ? Number(deck) : null,
  };
}

export function App() {
  const [{ page, deckId }, setRoute] = useState(readHash);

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
        {page === "review" && <ReviewPage key={deckId} deckId={deckId} />}
        {page === "library" && <LibraryPage />}
        {page === "progress" && <ProgressPage />}
      </main>
    </>
  );
}
