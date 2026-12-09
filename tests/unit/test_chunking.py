from itertools import pairwise
from pathlib import Path

import pytest

from app.rag.chunking import (
    Document,
    chunk_document,
    load_corpus,
    load_document,
    split_sections,
    split_text,
)

CORPUS = Path(__file__).resolve().parents[2] / "corpus"


def doc(text: str) -> Document:
    return Document(doc_id="d", title="T", text=text, version="v1")


def test_split_sections_uses_second_level_headings():
    md = "# Title\n\nintro\n\n## A\n\nalpha\n\n## B\n\nbeta"
    assert split_sections(md) == [("", "intro"), ("A", "alpha"), ("B", "beta")]


def test_split_sections_skips_empty_sections():
    assert split_sections("# T\n\n## A\n\n## B\n\nbeta") == [("B", "beta")]


def test_split_text_short_text_is_single_piece():
    assert split_text("hello   world", 100, 10) == ["hello world"]


def test_split_text_empty_returns_nothing():
    assert split_text("   ", 100, 10) == []


def test_split_text_respects_max_chars_and_word_boundaries():
    text = " ".join(f"word{i}" for i in range(100))
    pieces = split_text(text, 60, 15)
    assert len(pieces) > 1
    assert all(len(p) <= 60 for p in pieces)
    words = set(text.split())
    assert all(w in words for p in pieces for w in p.split())


def test_split_text_pieces_overlap():
    text = " ".join(f"w{i:03d}" for i in range(60))
    pieces = split_text(text, 50, 15)
    for left, right in pairwise(pieces):
        assert set(left.split()) & set(right.split())


def test_split_text_covers_whole_text():
    text = " ".join(f"w{i:03d}" for i in range(80))
    pieces = split_text(text, 50, 10)
    assert set(" ".join(pieces).split()) == set(text.split())


@pytest.mark.parametrize("max_chars,overlap", [(0, 0), (10, 10), (10, -1)])
def test_split_text_rejects_bad_parameters(max_chars, overlap):
    with pytest.raises(ValueError):
        split_text("abc", max_chars, overlap)


def test_chunk_numbers_are_sequential_per_document():
    md = "# T\n\n## A\n\n" + "alpha " * 200 + "\n\n## B\n\nbeta"
    chunks = chunk_document(doc(md), max_chars=100, overlap=10)
    assert [c.chunk_no for c in chunks] == list(range(len(chunks)))
    assert chunks[-1].heading == "B"
    assert all(c.doc_id == "d" and c.version == "v1" for c in chunks)


def test_load_corpus_has_ten_documents_with_titles():
    documents = load_corpus(CORPUS)
    assert len(documents) == 10
    assert all(d.title and d.version for d in documents)
    assert len({d.doc_id for d in documents}) == 10


def test_every_corpus_document_produces_chunks():
    for document in load_corpus(CORPUS):
        chunks = chunk_document(document)
        assert chunks, document.doc_id
        assert all(len(c.text) <= 500 for c in chunks)


def test_version_changes_with_content(tmp_path):
    path = tmp_path / "x.md"
    path.write_text("# X\n\n## A\n\none")
    first = load_document(path).version
    path.write_text("# X\n\n## A\n\ntwo")
    assert load_document(path).version != first
