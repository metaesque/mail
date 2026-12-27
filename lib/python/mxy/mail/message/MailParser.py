"""RFC822 MIME parser, DSN bounce analyzer, OOO filter, and quote stripper."""

import email
import email.message
import email.policy
import email.utils
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from mxy.core import mail as common_mail  # ThreadCleaner
from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # ProjectConfig, Watchlist

from .DocExtractor import DocExtractor
from .VendorMatcher import VendorMatcher

"""RFC822 MIME parser, DSN bounce analyzer, OOO filter, and quote stripper."""

"""RFC822 MIME parser, DSN bounce analyzer, OOO filter, and quote stripper."""

import email
import email.message
import email.policy
import email.utils
import html
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # ProjectConfig

from .DocExtractor import DocExtractor
from .VendorMatcher import VendorMatcher


class MailParser:
    """Parses RFC822 messages, bounce DSNs, vacation OOOs, and ownership."""

    CAMPAIGN_REF_TOKEN_RE = VendorMatcher.CAMPAIGN_REF_TOKEN_RE
    INLINE_REPLY_CUE_RE = common_mail.ThreadCleaner.INLINE_REPLY_CUE_RE
    OUTLOOK_HEADER_PREFIXES = common_mail.ThreadCleaner.OUTLOOK_HEADER_PREFIXES

    def __init__(
        self,
        extractor: Optional[DocExtractor] = None,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind attachment text/OCR extractor and campaign configuration."""
        self.extractor = extractor or DocExtractor()
        self.config = config or core.ProjectConfig()

    @classmethod
    def hasInlineCue(cls, top_text: str) -> bool:
        """Return True when top_text announces inline answers in quoted text."""
        return common_mail.ThreadCleaner.hasInlineCue(top_text)

    @classmethod
    def stripQuoted(cls, text: str) -> str:
        """Remove quoted history unless top prose signals inline answers."""
        return common_mail.ThreadCleaner.stripQuoted(text)

    @classmethod
    def refreshInline(cls, uid_cache: dict) -> int:
        """Recompute delta_body on cached messages announcing inline replies."""
        refreshed = 0
        for parsed in uid_cache.get("uids", {}).values():
            if not isinstance(parsed, dict):
                continue
            full_body = str(parsed.get("full_body") or "").strip()
            old_delta = str(parsed.get("delta_body") or "").strip()
            if not full_body or not cls.hasInlineCue(old_delta):
                continue
            new_delta = cls.stripQuoted(full_body)
            if new_delta != old_delta:
                parsed["delta_body"] = new_delta
                refreshed += 1
        return refreshed

    @classmethod
    def extractRefPrefixes(cls, text: str) -> Set[str]:
        """Extract uppercase campaign reference prefixes from message text."""
        return VendorMatcher.extractRefPrefixes(text)

    def detectBounceDsn(
        self,
        msg: email.message.EmailMessage,
        from_hdr: str,
        subj_hdr: str,
        full_body: str,
    ) -> dict:
        """Inspect MIME message for DSN bounce status, recipients, and keys."""
        raw_dsn = common_mail.ThreadCleaner.detectBounceDsn(
            msg,
            from_hdr,
            subj_hdr,
            full_body,
            self_addrs=(),
            header_keys=("X-WMC-Project", "X-WMC-RFQ-Key", "X-HCIP-RFQ-Key"),
        )
        if not raw_dsn["is_bounce"]:
            return {
                "is_bounce": False,
                "bounced_emails": [],
                "cc_bounced": False,
                "reason": "",
                "embedded_rfq_key": "",
                "embedded_project": "",
                "embedded_legacy_hcip_only": False,
            }
        hdrs = raw_dsn.get("embedded_headers") or {}
        proj = str(hdrs.get("X-WMC-Project") or "").strip()
        wmc_k = str(hdrs.get("X-WMC-RFQ-Key") or "").strip()
        hcip_k = str(hdrs.get("X-HCIP-RFQ-Key") or "").strip()
        legacy_only = bool(hcip_k and not wmc_k)
        rfq_key = wmc_k or (
            hcip_k if self.config.emit_legacy_hcip_headers else ""
        )
        if not rfq_key and self.config.ref_prefix:
            blob = f"{full_body}\n{msg.as_string()}"
            m_ref = re.search(
                rf"\b{re.escape(self.config.ref_prefix)}-([A-Za-z0-9_]+)\b",
                blob,
            )
            if m_ref:
                rfq_key = m_ref.group(1).strip()
        bounced = set(raw_dsn.get("bounced_emails") or ())
        cfg_cc = set(catalog.PackageCatalog.parseEmails(self.config.gmail_cc))
        cc_bounced = bool(cfg_cc & bounced)
        for self_addr in self.config.selfAddresses():
            bounced.discard(self_addr)
        return {
            "is_bounce": True,
            "bounced_emails": sorted(bounced),
            "cc_bounced": cc_bounced,
            "reason": str(raw_dsn.get("reason") or subj_hdr),
            "embedded_rfq_key": rfq_key,
            "embedded_project": proj,
            "embedded_legacy_hcip_only": legacy_only,
        }

    @classmethod
    def isVacationOoo(
        cls,
        msg: email.message.EmailMessage,
        from_hdr: str,
        subj_hdr: str,
        delta_body: str,
        has_atts: bool,
        self_addrs: Optional[Set[str]] = None,
    ) -> bool:
        """Return True when message is a pure vacation OOO without referrals."""
        policy = core.IdentityPolicy.fromConfig()
        excl = set(self_addrs or {catalog.PackageCatalog.GMAIL_USER.lower()})
        excl.update(policy.allAddresses())
        return common_mail.ThreadCleaner.isVacationOoo(
            msg,
            from_hdr,
            subj_hdr,
            delta_body,
            has_atts=has_atts,
            self_addrs=tuple(sorted(excl)),
        )

    def _extractAttachments(
        self, msg: email.message.EmailMessage, att_cache_dir: Path
    ) -> List[dict]:
        """Persist and extract text from non-bounce MIME attachments."""
        info: List[dict] = []
        for part in msg.iter_attachments():
            fname = part.get_filename()
            if not fname:
                continue
            safe_fname = re.sub(r"[^A-Za-z0-9._-]", "_", fname)
            att_cache_dir.mkdir(parents=True, exist_ok=True)
            out_path = att_cache_dir / safe_fname
            try:
                payload = part.get_payload(decode=True)
                if payload:
                    out_path.write_bytes(payload)
                    txt, flags = self.extractor.extractText(out_path)
                    info.append(
                        {
                            "filename": safe_fname,
                            "path": str(out_path),
                            "extracted_text": txt,
                            "zero_text_pdf": flags["zero_text_pdf"],
                            "ocr_engine": flags["ocr_engine"],
                        }
                    )
            except Exception as exc:
                info.append(
                    {
                        "filename": safe_fname,
                        "path": str(out_path),
                        "extracted_text": (
                            f"[Error extracting attachment: {exc}]"
                        ),
                        "zero_text_pdf": False,
                        "ocr_engine": None,
                    }
                )
        return info

    @staticmethod
    def _parseDateAndBody(
        msg: email.message.EmailMessage, date_hdr: str
    ) -> Tuple[float, str, str]:
        """Parse RFC822 Date header and extract plain-text message body."""
        try:
            dt = email.utils.parsedate_to_datetime(date_hdr)
            ts_epoch = dt.timestamp()
            local_dt = dt.astimezone() if dt.tzinfo else dt
            date_iso = local_dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            ts_epoch = time.time()
            date_iso = date_hdr
        plain_body, _ = common_mail.ThreadCleaner.extractBody(msg)
        return ts_epoch, date_iso, plain_body.strip()

    def parseEmailBytes(self, raw_bytes: bytes, att_cache_dir: Path) -> dict:
        """Parse raw RFC822 bytes, attachments, and direction/project tags."""
        msg = email.message_from_bytes(raw_bytes, policy=email.policy.default)
        x_proj = str(msg.get("X-WMC-Project", "")).strip()
        wmc_k = str(msg.get("X-WMC-RFQ-Key", "")).strip()
        hcip_k = str(msg.get("X-HCIP-RFQ-Key", "")).strip()
        legacy_only = bool(hcip_k and not wmc_k)
        x_key = wmc_k or (
            hcip_k if self.config.emit_legacy_hcip_headers else ""
        )

        from_hdr = str(msg.get("From", "")).strip()
        subj_hdr = str(msg.get("Subject", "")).strip()
        date_hdr = str(msg.get("Date", "")).strip()
        ts_epoch, date_iso, full_body = self._parseDateAndBody(msg, date_hdr)
        dsn = self.detectBounceDsn(msg, from_hdr, subj_hdr, full_body)
        x_proj = x_proj or dsn.get("embedded_project", "")
        legacy_only = legacy_only or bool(dsn.get("embedded_legacy_hcip_only"))
        x_key = x_key or dsn.get("embedded_rfq_key", "")

        delta_body = self.stripQuoted(full_body)
        atts = (
            []
            if dsn["is_bounce"]
            else self._extractAttachments(msg, att_cache_dir)
        )
        policy = self.config.identityPolicy
        self_excl = self.config.selfAddresses() | set(policy.allAddresses())
        is_ooo = (
            False
            if dsn["is_bounce"] or policy.isFirstPartySender(from_hdr)
            else self.isVacationOoo(
                msg, from_hdr, subj_hdr, delta_body, bool(atts), self_excl
            )
        )
        direction = policy.classifyDirection(
            from_hdr, is_bounce=bool(dsn["is_bounce"]), is_ooo=is_ooo
        )

        return {
            "message_id": " ".join(str(msg.get("Message-ID", "")).split()),
            "x_wmc_project": x_proj,
            "x_rfq_key": x_key,
            "has_legacy_hcip_only": legacy_only,
            "from": from_hdr,
            "to": str(msg.get("To", "")).strip(),
            "cc": str(msg.get("Cc", "")).strip(),
            "subject": subj_hdr,
            "date": date_iso,
            "timestamp": ts_epoch,
            "direction": direction,
            "bounced_emails": dsn["bounced_emails"],
            "cc_bounced": bool(dsn.get("cc_bounced", False)),
            "bounce_reason": dsn["reason"],
            "in_reply_to": " ".join(str(msg.get("In-Reply-To", "")).split()),
            "references": " ".join(str(msg.get("References", "")).split()),
            "full_body": full_body,
            "delta_body": delta_body,
            "attachments": atts,
        }

    @staticmethod
    def sharedIdentifiers(
        records: List[dict],
    ) -> Tuple[Dict[str, int], Dict[str, int]]:
        """Count domain and email frequency across records for shared contacts."""
        return VendorMatcher.sharedIdentifiers(records)

    @staticmethod
    def scoreSharedText(text: str, record: dict) -> int:
        """Score keyword overlap when disambiguating shared vendor domains."""
        return VendorMatcher.scoreSharedText(text, record)

    @classmethod
    def belongsToVendor(
        cls,
        parsed_msg: dict,
        record: dict,
        all_records: Optional[List[dict]] = None,
        shared_info: Optional[Tuple[Dict[str, int], Dict[str, int]]] = None,
        config: Optional[core.ProjectConfig] = None,
        watchlist: Optional[core.Watchlist] = None,
        wl_rules: Optional[List[dict]] = None,
    ) -> bool:
        """Return True when parsed_msg belongs to record project and vendor."""
        return VendorMatcher.belongsToVendor(
            parsed_msg,
            record,
            all_records=all_records,
            shared_info=shared_info,
            config=config,
            watchlist=watchlist,
            wl_rules=wl_rules,
        )

    has_inline_reply_cue = hasInlineCue
    strip_quoted_reply = stripQuoted
    refresh_cached_inline_replies = refreshInline
    extract_reference_prefixes = extractRefPrefixes
    detect_bounce_dsn = detectBounceDsn
    is_pure_vacation_ooo = isVacationOoo
    parse_email_bytes = parseEmailBytes
    compute_shared_identifiers = sharedIdentifiers
    score_shared_vendor_text = scoreSharedText
    message_belongs_to_vendor = belongsToVendor
