import argparse
import asyncio
from pathlib import Path

from app.core.config import settings
from app.rag.chunking import load_corpus
from app.rag.embeddings import OpenAICompatibleEmbedder
from app.rag.ingest import ingest_documents
from app.rag.mongo_store import MongoChunkStore

DEFAULT_CORPUS = Path(__file__).resolve().parents[2] / "corpus"


async def run_ingest(corpus: Path, force: bool) -> None:
    store = MongoChunkStore.from_url(settings.mongo_url, settings.mongo_db)
    await store.ensure_indexes()
    embedder = OpenAICompatibleEmbedder(
        settings.llm_base_url, settings.llm_api_key, settings.embedding_model
    )
    report = await ingest_documents(load_corpus(corpus), embedder, store, force=force)
    print(f"ingested={len(report.ingested)} skipped={len(report.skipped)} chunks={report.chunks}")
    for stat in await store.chunks_per_document():
        print(f"{stat.doc_id:<28}{stat.chunks}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.rag.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest")
    ingest.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    ingest.add_argument("--force", action="store_true")
    args = parser.parse_args()
    asyncio.run(run_ingest(args.corpus, args.force))


if __name__ == "__main__":
    main()
