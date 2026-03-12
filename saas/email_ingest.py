"""E-Mail ingest for Beleg-Inbox.

Supports:
- Uploading .eml files in the UI.
- Receiving raw RFC822 via a tokenized webhook endpoint (mailhook).

We parse attachments and create individual Inbox items per attachment.

This module uses only Python stdlib (email).
"""

from __future__ import annotations

from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from typing import List, Optional


@dataclass
class EmailAttachment:
    filename: str
    content_type: str
    payload: bytes


@dataclass
class ParsedEmail:
    subject: str
    from_addr: str
    to_addr: str
    date: str
    message_id: str
    attachments: List[EmailAttachment]


_ALLOWED_ATTACHMENT_MIME_PREFIXES = (
    "application/pdf",
    "image/",
    "application/xml",
    "text/xml",
)

_ALLOWED_ATTACHMENT_EXTS = (
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".xml",
)


def _is_allowed_attachment(filename: str, content_type: str) -> bool:
    fn = (filename or "").lower().strip()
    ct = (content_type or "").lower().strip()
    if any(fn.endswith(ext) for ext in _ALLOWED_ATTACHMENT_EXTS):
        return True
    if any(ct.startswith(pfx) for pfx in _ALLOWED_ATTACHMENT_MIME_PREFIXES):
        return True
    return False


def parse_eml_bytes(raw: bytes) -> ParsedEmail:
    msg = BytesParser(policy=policy.default).parsebytes(raw)

    subject = str(msg.get("subject") or "")
    from_addr = str(msg.get("from") or "")
    to_addr = str(msg.get("to") or "")
    date = str(msg.get("date") or "")
    message_id = str(msg.get("message-id") or "")

    attachments: List[EmailAttachment] = []

    if msg.is_multipart():
        for part in msg.walk():
            # skip container parts
            if part.is_multipart():
                continue

            disp = (part.get_content_disposition() or "").lower()
            filename = part.get_filename() or ""
            content_type = part.get_content_type() or ""

            # Use disposition OR filename OR content-type heuristics
            if disp not in ("attachment", "inline") and not filename:
                continue

            if not _is_allowed_attachment(filename, content_type):
                continue

            try:
                payload = part.get_payload(decode=True) or b""
            except Exception:
                payload = b""

            if not payload:
                continue

            # Default filename
            if not filename:
                # crude extension based on mime
                ext = ""
                ct_low = content_type.lower()
                if "pdf" in ct_low:
                    ext = ".pdf"
                elif ct_low.startswith("image/jpeg"):
                    ext = ".jpg"
                elif ct_low.startswith("image/png"):
                    ext = ".png"
                elif "xml" in ct_low:
                    ext = ".xml"
                filename = f"attachment{len(attachments)+1}{ext}"

            attachments.append(EmailAttachment(filename=filename, content_type=content_type, payload=payload))

    return ParsedEmail(
        subject=subject,
        from_addr=from_addr,
        to_addr=to_addr,
        date=date,
        message_id=message_id,
        attachments=attachments,
    )
