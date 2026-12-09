from collections import defaultdict
from pathlib import Path

from llama_index.core import Document as LlamaDocument
from llama_index.core import SimpleDirectoryReader, VectorStoreIndex
from llama_index.core.base.embeddings.base import BaseEmbedding
from llama_index.core.ingestion import IngestionPipeline
from llama_index.core.llms import MockLLM
from llama_index.core.node_parser import MarkdownNodeParser, SentenceSplitter
from llama_index.core.retrievers import BaseRetriever, QueryFusionRetriever
from llama_index.core.schema import BaseNode, NodeWithScore, QueryBundle
from llama_index.embeddings.openai_like import OpenAILikeEmbedding
from llama_index.retrievers.bm25 import BM25Retriever

from app.rag.chunking import Chunk
from app.rag.embeddings import HashingEmbedder
from app.rag.retriever import Mode, SearchHit


class HashingLlamaEmbedding(BaseEmbedding):
    dim: int = 512

    def _vector(self, text: str) -> list[float]:
        return HashingEmbedder(dim=self.dim)._embed_one(text)

    def _get_query_embedding(self, query: str) -> list[float]:
        return self._vector(query)

    async def _aget_query_embedding(self, query: str) -> list[float]:
        return self._vector(query)

    def _get_text_embedding(self, text: str) -> list[float]:
        return self._vector(text)


def ollama_embedding(base_url: str, api_key: str, model: str) -> BaseEmbedding:
    return OpenAILikeEmbedding(
        model_name=model, api_base=base_url, api_key=api_key, embed_batch_size=32
    )


def load_llama_documents(directory: Path) -> list[LlamaDocument]:
    return SimpleDirectoryReader(str(directory), required_exts=[".md"]).load_data()


def build_nodes(
    documents: list[LlamaDocument], *, chunk_size: int = 128, chunk_overlap: int = 20
) -> list[BaseNode]:
    pipeline = IngestionPipeline(
        transformations=[
            MarkdownNodeParser(),
            SentenceSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap),
        ]
    )
    nodes = pipeline.run(documents=documents)
    return [n for n in nodes if not _is_title_only(n.get_content())]


def _heading_of(text: str) -> str | None:
    first = text.lstrip().split("\n", 1)[0].strip()
    if first.startswith("#"):
        return first.lstrip("#").strip()
    return None


def _is_title_only(text: str) -> bool:
    stripped = text.strip()
    return "\n" not in stripped and stripped.startswith("#")


class LlamaRetriever:
    def __init__(
        self,
        nodes: list[BaseNode],
        embed_model: BaseEmbedding,
        versions: dict[str, str],
        *,
        candidates: int = 10,
    ) -> None:
        self.versions = versions
        self.candidates = candidates
        counters: dict[str, int] = defaultdict(int)
        headings: dict[str, str] = {}
        self._chunks: dict[str, Chunk] = {}
        for node in nodes:
            doc_id = Path(node.metadata["file_name"]).stem
            text = node.get_content()
            headings[doc_id] = _heading_of(text) or headings.get(doc_id, "")
            parts = [p for p in node.metadata.get("header_path", "/").split("/") if p]
            self._chunks[node.node_id] = Chunk(
                doc_id=doc_id,
                chunk_no=counters[doc_id],
                title=parts[0] if parts else doc_id,
                heading=headings[doc_id],
                text=text,
                version=versions[doc_id],
            )
            counters[doc_id] += 1

        index = VectorStoreIndex(nodes, embed_model=embed_model)
        self._vector = index.as_retriever(similarity_top_k=candidates)
        self._bm25 = BM25Retriever.from_defaults(
            nodes=nodes, similarity_top_k=candidates, language="english"
        )
        self._hybrid = QueryFusionRetriever(
            [self._vector, self._bm25],
            similarity_top_k=candidates,
            num_queries=1,
            mode="reciprocal_rerank",
            use_async=True,
            llm=MockLLM(),
        )

    @classmethod
    def from_directory(cls, directory: Path, embed_model: BaseEmbedding) -> LlamaRetriever:
        documents = load_llama_documents(directory)
        versions = {Path(d.metadata["file_name"]).stem: d.hash[:12] for d in documents}
        return cls(build_nodes(documents), embed_model, versions)

    def _retriever_for(self, mode: Mode) -> BaseRetriever:
        return {"hybrid": self._hybrid, "vector": self._vector, "keyword": self._bm25}[mode]

    async def search(self, query: str, *, k: int = 3, mode: Mode = "hybrid") -> list[SearchHit]:
        found: list[NodeWithScore] = await self._retriever_for(mode).aretrieve(QueryBundle(query))
        return [SearchHit(self._chunks[item.node.node_id], item.score or 0.0) for item in found[:k]]
