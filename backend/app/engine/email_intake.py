"""Email intake: AP invoices arrive by email, so a forwarded .eml is a first-class input.

The message is parsed with the standard library only. Every PDF attachment becomes its own run through the
same six-stage pipeline; the sender, subject and date are kept on the run for the audit trail.
"""

from __future__ import annotations

import email
from dataclasses import dataclass, field
from email import policy
from email.utils import parseaddr

MAX_ATTACHMENTS = 5


class EmailIntakeError(ValueError):
    pass


@dataclass
class EmailAttachment:
    filename: str
    data: bytes


@dataclass
class ParsedEmail:
    sender: str
    sender_name: str
    subject: str
    date: str | None
    attachments: list[EmailAttachment] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def intake(self, attachment: str, index: int) -> dict:
        return {"channel": "email", "from": self.sender, "from_name": self.sender_name, "subject": self.subject,
                "date": self.date, "attachment": attachment, "attachment_index": index,
                "attachments_total": len(self.attachments), "skipped": self.skipped}


def is_email(filename: str | None, content_type: str | None) -> bool:
    return (filename or "").lower().endswith(".eml") or (content_type or "").lower() == "message/rfc822"


def parse_email(raw: bytes) -> ParsedEmail:
    if not raw.strip():
        raise EmailIntakeError("Empty email file")
    try:
        msg = email.message_from_bytes(raw, policy=policy.default)
    except Exception as exc:  # pragma: no cover - the stdlib parser is very lenient
        raise EmailIntakeError(f"Could not parse the email ({exc.__class__.__name__})") from exc
    if not msg.keys():
        raise EmailIntakeError("Not an email message (no headers found)")
    name, addr = parseaddr(str(msg.get("From", "")))
    parsed = ParsedEmail(sender=addr or "unknown sender", sender_name=name, subject=str(msg.get("Subject", "")),
                         date=str(msg.get("Date")) if msg.get("Date") else None)
    for part in msg.walk():
        if part.is_multipart():
            continue
        fname = part.get_filename() or ""
        ctype = part.get_content_type()
        is_pdf = ctype in ("application/pdf", "application/x-pdf") or fname.lower().endswith(".pdf")
        if not is_pdf:
            if fname:
                parsed.skipped.append(fname)
            continue
        data = part.get_payload(decode=True) or b""
        if len(parsed.attachments) >= MAX_ATTACHMENTS:
            parsed.skipped.append(fname or "attachment.pdf")
            continue
        parsed.attachments.append(EmailAttachment(filename=fname or f"attachment-{len(parsed.attachments) + 1}.pdf",
                                                  data=data))
    if not parsed.attachments:
        extra = f" (found: {', '.join(parsed.skipped)})" if parsed.skipped else ""
        raise EmailIntakeError(f"The email has no PDF invoice attached{extra}")
    return parsed
