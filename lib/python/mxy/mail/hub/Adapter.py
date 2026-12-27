"""Pluggable switchboard hub adapter contract and Google account guards."""

import email.utils
import json
from typing import Any, Dict, Mapping, Optional, Tuple
import urllib.error
import urllib.request

from .MessageEnvelope import MessageEnvelope


class Adapter:
    """Base contract for Workspace Chat and self-hosted web/relay adapters."""

    CONSUMER_GOOGLE_DOMAINS = frozenset({"gmail.com", "googlemail.com"})
    ADAPTER_KINDS: Tuple[str, ...] = (
        "google_chat_workspace",
        "metacomm_web_hub",
    )
    ADAPTER_KIND: str = "base"

    def __init__(self, account_email: str = "") -> None:
        """Bind normalized operator account email for eligibility checks."""
        self.account_email = self.normalizeEmail(account_email)

    @staticmethod
    def normalizeEmail(raw_account: str) -> str:
        """Extract and lowercase an RFC-style email address from raw text."""
        _disp, addr = email.utils.parseaddr(str(raw_account or "").strip())
        candidate = (addr or str(raw_account or "").strip()).lower()
        return candidate if "@" in candidate and " " not in candidate else ""

    @classmethod
    def extractDomain(cls, raw_account: str) -> str:
        """Return lowercase domain portion of raw_account, or empty string."""
        norm = cls.normalizeEmail(raw_account)
        if "@" not in norm:
            return ""
        local_part, domain = norm.rsplit("@", 1)
        if not local_part or "." not in domain:
            return ""
        return domain

    @classmethod
    def isConsumerAccount(cls, raw_account: str) -> bool:
        """Return True when raw_account uses gmail.com or googlemail.com."""
        return cls.extractDomain(raw_account) in cls.CONSUMER_GOOGLE_DOMAINS

    @classmethod
    def isWorkspaceAccount(cls, raw_account: str) -> bool:
        """Return True when raw_account uses a non-consumer custom domain."""
        domain = cls.extractDomain(raw_account)
        if not domain:
            return False
        return domain not in cls.CONSUMER_GOOGLE_DOMAINS

    @classmethod
    def selectAdapterKind(cls, raw_account: str) -> str:
        """Select google_chat_workspace for Workspace domains else web hub."""
        if cls.isWorkspaceAccount(raw_account):
            return "google_chat_workspace"
        return "metacomm_web_hub"

    @property
    def adapterKind(self) -> str:
        """Return canonical adapter identifier string."""
        return self.ADAPTER_KIND

    def supportsAccount(self, account_email: Optional[str] = None) -> bool:
        """Return True when this adapter supports target or bound account."""
        target = (
            self.account_email if account_email is None else str(account_email)
        )
        return bool(target is not None)

    def assertSupported(self, account_email: Optional[str] = None) -> str:
        """Verify adapter compatibility for account or raise PermissionError."""
        raw_target = (
            self.account_email if account_email is None else str(account_email)
        )
        norm = self.normalizeEmail(raw_target)
        if not self.supportsAccount(raw_target):
            raise PermissionError(
                f"Adapter {self.adapterKind!r} is unavailable for account "
                f"{raw_target!r}."
            )
        return norm

    @staticmethod
    def postJson(
        url: str,
        payload: Mapping[str, Any],
        headers: Optional[Mapping[str, str]] = None,
        timeout_sec: float = 15.0,
    ) -> Tuple[int, Dict[str, Any]]:
        """Send an HTTP JSON POST request and return (status_code, dict)."""
        encoded = json.dumps(dict(payload), ensure_ascii=False).encode("utf-8")
        req_headers = {"Content-Type": "application/json; charset=utf-8"}
        for key, val in (headers or {}).items():
            req_headers[str(key)] = str(val)
        req = urllib.request.Request(
            url, data=encoded, headers=req_headers, method="POST"
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=timeout_sec) as resp:
                code = int(getattr(resp, "status", 200) or 200)
                raw_txt = resp.read().decode("utf-8", errors="replace")
                parsed = json.loads(raw_txt) if raw_txt.strip() else {}
                body = (
                    parsed if isinstance(parsed, dict) else {"result": parsed}
                )
                return code, body
        except urllib.error.HTTPError as exc:
            err_txt = (
                exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            )
            try:
                err_obj = (
                    json.loads(err_txt)
                    if err_txt.strip()
                    else {"error": err_txt}
                )
            except json.JSONDecodeError:
                err_obj = {"error": err_txt[:240]}
            body = (
                err_obj
                if isinstance(err_obj, dict)
                else {"error": str(err_obj)}
            )
            return int(exc.code), body

    def publishEnvelope(
        self,
        envelope: MessageEnvelope,
        contact: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Publish an inbound or outbound envelope into the hub surface."""
        _ = (envelope, contact)
        raise NotImplementedError("Subclasses must implement publishEnvelope.")
