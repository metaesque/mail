"""Human-gated Gmail IMAP Drafts client delegating to mxy.core.mail."""

from email.message import EmailMessage
from pathlib import Path
import time
from typing import Any, Callable, Dict, Optional, Union

from mxy.core import mail as common_mail  # ImapClient


class DraftClient:
    """Stages MIME drafts into IMAP Drafts or atomic offline .eml files."""

    DEFAULT_MAILBOX = common_mail.ImapClient.DEFAULT_MAILBOX
    UNFOLDED_SMTP_POLICY = common_mail.ImapClient.UNFOLDED_SMTP_POLICY

    def __init__(
        self,
        imap_factory: Optional[Callable[[], Any]] = None,
        mailbox: str = DEFAULT_MAILBOX,
        fallback_dir: Optional[Path] = None,
        clock_fn: Callable[[], float] = time.time,
        quote_mailbox: bool = True,
    ) -> None:
        """Bind optional IMAP factory, target mailbox, .eml dir, and clock."""
        self._client = common_mail.ImapClient(
            imap_factory=imap_factory,
            mailbox=mailbox,
            fallback_dir=fallback_dir,
            clock_fn=clock_fn,
            quote_mailbox=quote_mailbox,
        )
        self.mailbox = self._client.mailbox
        self.fallback_dir = self._client.fallback_dir

    @classmethod
    def serializeMessage(cls, msg: Union[EmailMessage, bytes]) -> bytes:
        """Serialize EmailMessage with unfolded policy or pass through bytes."""
        return common_mail.ImapClient.serializeMessage(msg)

    def stageEml(
        self,
        msg: Union[EmailMessage, bytes],
        slug: str = "draft",
        out_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Atomically persist raw RFC 5322 MIME bytes to a local .eml file."""
        return self._client.stageEml(msg, slug=slug, out_dir=out_dir)

    def appendImap(
        self,
        msg: Union[EmailMessage, bytes],
        imap: Optional[Any] = None,
        mailbox: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Append MIME draft into IMAP Drafts without sending or expunging."""
        return self._client.appendImap(msg, imap=imap, mailbox=mailbox)

    def stageDraft(
        self,
        msg: Union[EmailMessage, bytes],
        imap: Optional[Any] = None,
        slug: str = "draft",
        fallback_dir: Optional[Path] = None,
        allow_fallback: bool = True,
        mailbox: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Append to IMAP Drafts, falling back to local .eml when offline."""
        return self._client.stageDraft(
            msg,
            imap=imap,
            slug=slug,
            fallback_dir=fallback_dir,
            allow_fallback=allow_fallback,
            mailbox=mailbox,
        )
