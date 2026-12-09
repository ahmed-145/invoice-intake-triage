"""Read a mailbox drop folder of .eml files and pull out attachments."""
from __future__ import annotations

import email
import hashlib
import email.policy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator


@dataclass
class Attachment:
    filename: str
    content: bytes
    sha256: str
    is_pdf: bool


@dataclass
class EmailItem:
    path: Path
    message_id: str
    sender: str
    subject: str
    received_at: str
    attachments: list[Attachment] = field(default_factory=list)

    @property
    def pdf_attachments(self) -> list[Attachment]:
        return [a for a in self.attachments if a.is_pdf]


def _is_pdf(filename: str, content_type: str) -> bool:
    return filename.lower().endswith(".pdf") or content_type == "application/pdf"


def iter_emails(inbox: Path) -> Iterator[EmailItem]:
    """Yield every .eml in the drop folder, oldest filename first."""
    for path in sorted(inbox.glob("*.eml")):
        msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        attachments: list[Attachment] = []
        for part in msg.iter_attachments():
            filename = part.get_filename() or "unnamed"
            payload = part.get_payload(decode=True) or b""
            attachments.append(
                Attachment(
                    filename=filename,
                    content=payload,
                    sha256=hashlib.sha256(payload).hexdigest(),
                    is_pdf=_is_pdf(filename, part.get_content_type()),
                )
            )
        yield EmailItem(
            path=path,
            message_id=(msg.get("Message-ID") or "").strip(),
            sender=(msg.get("From") or "").strip(),
            subject=(msg.get("Subject") or "").strip(),
            received_at=(msg.get("Date") or "").strip(),
            attachments=attachments,
        )
