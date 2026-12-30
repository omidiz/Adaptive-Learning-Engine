"""Uploaded learning files."""

import hashlib
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ale.content.documents import DocumentKind, read_document, render_pdf_page
from ale.content.verify import has_text
from ale.db.models import Deck, Document, DocumentPage, Domain
from ale.services.library import lock_deck


class DocumentNotFound(Exception):
    """The document, or the page asked for, does not exist."""


@dataclass(frozen=True)
class DocumentSummary:
    id: int
    deck_id: int
    deck_name: str
    domain: str
    filename: str
    kind: str
    pages: int
    pages_without_text: int


@dataclass(frozen=True)
class PageView:
    content: bytes
    media_type: str


def add_document(
    session: Session, user_id: int, deck_name: str, domain: Domain, filename: str, data: bytes
) -> DocumentSummary:
    """Store a file. The same file in the same deck is stored once."""
    # Read before touching the database: an unreadable file must not leave an empty deck.
    read = read_document(data)
    deck = lock_deck(session, user_id, deck_name, domain)
    digest = hashlib.sha256(data).hexdigest()
    document_id = session.scalar(
        select(Document.id).where(Document.deck_id == deck.id, Document.content_hash == digest)
    )
    if document_id is None:
        document = Document(
            deck_id=deck.id,
            filename=filename[-300:],
            kind=read.kind,
            content=data,
            content_hash=digest,
        )
        session.add(document)
        session.flush()
        session.add_all(
            DocumentPage(document_id=document.id, number=number, text=text, has_text=has_text(text))
            for number, text in enumerate(read.pages, start=1)
        )
        session.flush()
        document_id = document.id
    return get_summary(session, user_id, document_id)


def list_documents(session: Session, user_id: int) -> list[DocumentSummary]:
    return [
        DocumentSummary(*row)
        for row in session.execute(_summaries(user_id).order_by(Document.id.desc()))
    ]


def get_summary(session: Session, user_id: int, document_id: int) -> DocumentSummary:
    row = session.execute(_summaries(user_id).where(Document.id == document_id)).one_or_none()
    if row is None:
        raise DocumentNotFound
    return DocumentSummary(*row)


def _summaries(user_id: int):
    """Columns in the order of DocumentSummary."""
    return (
        select(
            Document.id,
            Deck.id,
            Deck.name,
            Deck.domain,
            Document.filename,
            Document.kind,
            func.count(),
            func.count().filter(~DocumentPage.has_text),
        )
        .join(Deck, Deck.id == Document.deck_id)
        .join(DocumentPage, DocumentPage.document_id == Document.id)
        .where(Deck.user_id == user_id)
        .group_by(Document.id, Deck.id)
    )


def get_document(session: Session, user_id: int, document_id: int) -> Document:
    document = session.scalars(
        select(Document)
        .join(Deck, Deck.id == Document.deck_id)
        .where(Document.id == document_id, Deck.user_id == user_id)
    ).one_or_none()
    if document is None:
        raise DocumentNotFound
    return document


def delete_document(session: Session, user_id: int, document_id: int) -> None:
    session.delete(get_document(session, user_id, document_id))


def show_page(session: Session, user_id: int, document_id: int, number: int) -> PageView:
    document = get_document(session, user_id, document_id)
    page = session.get(DocumentPage, (document_id, number))
    if page is None:
        raise DocumentNotFound
    if document.kind == DocumentKind.PDF:
        return PageView(render_pdf_page(document.content, number), "image/jpeg")
    return PageView(page.text.encode(), "text/plain; charset=utf-8")
