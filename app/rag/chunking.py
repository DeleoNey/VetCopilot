import hashlib
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    text: str
    version: str


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    chunk_no: int
    title: str
    heading: str
    text: str
    version: str


_HEADING = re.compile(r"^(#{1,2})\s+(.+?)\s*$", re.MULTILINE)


def load_document(path: Path) -> Document:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"^#\s+(.+?)\s*$", text, re.MULTILINE)
    title = match.group(1) if match else path.stem
    version = hashlib.sha256(text.encode()).hexdigest()[:12]
    return Document(doc_id=path.stem, title=title, text=text, version=version)


def load_corpus(directory: Path) -> list[Document]:
    return [load_document(p) for p in sorted(directory.glob("*.md"))]


def split_sections(markdown: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    heading = ""
    last_end = 0
    for match in _HEADING.finditer(markdown):
        body = markdown[last_end : match.start()].strip()
        if body:
            sections.append((heading, body))
        heading = match.group(2) if len(match.group(1)) == 2 else ""
        last_end = match.end()
    tail = markdown[last_end:].strip()
    if tail:
        sections.append((heading, tail))
    return sections


def split_text(text: str, max_chars: int, overlap: int) -> list[str]:
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if not 0 <= overlap < max_chars:
        raise ValueError("overlap must be in [0, max_chars)")
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return [text] if text else []

    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            space = text.rfind(" ", start + overlap + 1, end)
            if space != -1:
                end = space
        pieces.append(text[start:end].strip())
        if end >= len(text):
            break
        start = end - overlap
        space = text.find(" ", start)
        if 0 <= space < end:
            start = space + 1
    return pieces


def chunk_document(document: Document, *, max_chars: int = 500, overlap: int = 80) -> list[Chunk]:
    chunks: list[Chunk] = []
    for heading, body in split_sections(document.text):
        for piece in split_text(body, max_chars, overlap):
            chunks.append(
                Chunk(
                    doc_id=document.doc_id,
                    chunk_no=len(chunks),
                    title=document.title,
                    heading=heading,
                    text=piece,
                    version=document.version,
                )
            )
    return chunks
