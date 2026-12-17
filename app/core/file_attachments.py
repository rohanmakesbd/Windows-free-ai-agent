"""User-selected chat attachments and local text extraction.

Attachments are deliberately opt-in.  This module never uploads a file and does not perform OCR:
plain text documents are converted into prompt text, while images contribute only their filename and
an explicit "reference only" note.  The UI owns the file picker and decides when the returned prompt
is sent to the configured provider.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

SUPPORTED_SUFFIXES = frozenset({".txt", ".md", ".csv", ".pdf", ".docx", ".png", ".jpg", ".jpeg"})
TEXT_SUFFIXES = frozenset({".txt", ".md", ".csv"})
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg"})


@dataclass(frozen=True)
class FileAttachment:
    """A successfully selected file, with extracted text when the format supports it."""

    path: str
    name: str
    kind: str
    extracted_text: str = ""

    @property
    def is_image(self) -> bool:
        return self.kind == "image"

    def prompt_block(self) -> str:
        """Return the labelled, user-visible representation sent with the next prompt."""
        if self.is_image:
            body = "[ছবি কেবল রেফারেন্স হিসেবে যুক্ত হয়েছে; OCR করা হয়নি]"
        else:
            body = self.extracted_text or "[ফাইলটি খালি]"
        return f"--- ফাইল: {self.name} ---\n{body}"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict) -> "FileAttachment":
        return cls(
            path=str(value["path"]),
            name=str(value["name"]),
            kind=str(value["kind"]),
            extracted_text=str(value.get("extracted_text", "")),
        )


def _read_text(path: Path) -> str:
    # UTF-8 with BOM support is predictable for files created by the app and common editors.  A
    # decoding error is intentionally raised so the UI can tell the user this file was unreadable.
    return path.read_text(encoding="utf-8-sig")


def _read_pdf(path: Path) -> str:
    # Imported lazily so a missing optional runtime install affects only PDF attachments, not app
    # startup or the other attachment formats.
    import pdfplumber

    with pdfplumber.open(str(path)) as document:
        pages = [(page.extract_text() or "").strip() for page in document.pages]
    return "\n\n".join(page for page in pages if page)


def _read_docx(path: Path) -> str:
    # python-docx is also lazy for the same reason as pdfplumber above.
    from docx import Document

    document = Document(str(path))
    parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def extract_file(file_path: str | Path) -> FileAttachment:
    """Read one supported, user-selected file without mutating it.

    ``ValueError`` and the original extraction exception are allowed to reach the caller.  The UI
    turns them into a visible toast instead of silently dropping a bad or corrupt file.
    """
    path = Path(file_path).expanduser().resolve()
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Unsupported attachment type: {suffix or '(no extension)'}")
    if not path.is_file():
        raise FileNotFoundError(f"File does not exist: {path}")

    if suffix in TEXT_SUFFIXES:
        return FileAttachment(str(path), path.name, "text", _read_text(path))
    if suffix == ".pdf":
        return FileAttachment(str(path), path.name, "text", _read_pdf(path))
    if suffix == ".docx":
        return FileAttachment(str(path), path.name, "text", _read_docx(path))
    # Images are intentionally not opened.  No OCR or binary image upload is performed.
    return FileAttachment(str(path), path.name, "image")


def extract_files(file_paths: Iterable[str | Path]) -> dict[str, list]:
    """Extract every selected path, returning successes and per-file errors.

    A bad file does not prevent the remaining selected files from being attached.  Error strings
    retain the exception type and message so the UI can present an actionable toast.
    """
    attachments: list[dict[str, str]] = []
    errors: list[str] = []
    for file_path in file_paths:
        try:
            attachments.append(extract_file(file_path).to_dict())
        except Exception as exc:  # the boundary is the file picker worker, not application startup
            name = Path(file_path).name or str(file_path)
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    return {"attachments": attachments, "errors": errors}


def build_attachment_prompt(text: str, attachments: Iterable[FileAttachment]) -> str:
    """Place labelled file content before the user's typed message."""
    typed = (text or "").strip()
    blocks = [attachment.prompt_block() for attachment in attachments]
    if typed:
        blocks.append(typed)
    return "\n\n".join(blocks)
