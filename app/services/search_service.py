import logging

from pymongo.errors import PyMongoError

from app.core.exceptions import SearchUnavailableError
from app.rag.embeddings import EmbeddingError
from app.rag.retriever import Mode, Retriever, SearchHit

logger = logging.getLogger(__name__)


class SearchService:
    def __init__(self, retriever: Retriever) -> None:
        self.retriever = retriever

    async def search(self, query: str, *, k: int, mode: Mode) -> list[SearchHit]:
        try:
            return await self.retriever.search(query, k=k, mode=mode)
        except (EmbeddingError, PyMongoError) as exc:
            logger.warning("search failed", extra={"error": type(exc).__name__})
            raise SearchUnavailableError() from exc
