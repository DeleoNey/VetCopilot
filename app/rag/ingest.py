from dataclasses import dataclass

from app.rag.chunking import Document, chunk_document
from app.rag.embeddings import Embedder
from app.rag.store import ChunkStore, StoredChunk


@dataclass(frozen=True)
class IngestReport:
    ingested: list[str]
    skipped: list[str]
    chunks: int


async def ingest_documents(
    documents: list[Document],
    embedder: Embedder,
    store: ChunkStore,
    *,
    max_chars: int = 500,
    overlap: int = 80,
    force: bool = False,
) -> IngestReport:
    ingested: list[str] = []
    skipped: list[str] = []
    total = 0
    for document in documents:
        if not force and await store.get_version(document.doc_id) == document.version:
            skipped.append(document.doc_id)
            continue
        chunks = chunk_document(document, max_chars=max_chars, overlap=overlap)
        vectors = await embedder.embed([f"{c.title}. {c.heading}. {c.text}" for c in chunks])
        await store.replace_document(
            document.doc_id,
            [StoredChunk(c, v, embedder.model) for c, v in zip(chunks, vectors, strict=True)],
        )
        ingested.append(document.doc_id)
        total += len(chunks)
    return IngestReport(ingested=ingested, skipped=skipped, chunks=total)
