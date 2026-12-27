"""RFQ address parser, BOM metadata lookup, unfolded MIME builder, and previewer."""

from email.message import EmailMessage
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Mapping, Optional

from mxy.core import mail as common_mail  # MimeCodec
from mxy.mail import core  # ProjectConfig


class MimeBuilder:
    """Builds validated multipart RFQ MIME messages, queries, and preview files."""

    GMAIL_USER = "wade@hq.example.com"
    SENDER_DISPLAY = "Wade Holst <wade@hq.example.com>"
    CONSUMER_AND_SELF_DOMAINS = {
        "gmail.com",
        "googlemail.com",
        "googlegroups.com",
        "yahoo.com",
        "yahoo.ca",
        "hotmail.com",
        "outlook.com",
        "live.com",
        "icloud.com",
        "me.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "hq.example.com",
        "metaxy.org",
        "haysinnovation.ca",
    }
    UNFOLDED_SMTP_POLICY = common_mail.MimeCodec.UNFOLDED_SMTP_POLICY

    @staticmethod
    def parseEmails(raw_val: Any) -> List[str]:
        """Extract deduplicated lowercase email addresses from raw input."""
        return common_mail.MimeCodec.parseEmails(raw_val)

    @classmethod
    def parseDomains(
        cls,
        raw_domains: Any,
        config: Optional[core.ProjectConfig] = None,
    ) -> List[str]:
        """Extract non-consumer corporate domains from a string or iterable."""
        policy = core.IdentityPolicy.fromConfig(config)
        excluded = cls.CONSUMER_AND_SELF_DOMAINS | set(policy.allDomains())
        return common_mail.MimeCodec.parseDomains(
            raw_domains, excluded_domains=tuple(sorted(excluded))
        )

    @classmethod
    def vendorEmails(cls, vendor: dict) -> List[str]:
        """Return configured active email addresses for a vendor or contact."""
        if "contacts" in vendor and isinstance(vendor["contacts"], list):
            return [
                c["email"].strip().lower()
                for c in vendor["contacts"]
                if isinstance(c, dict) and "email" in c and "@" in c["email"]
            ]
        if "emails" in vendor and vendor.get("emails"):
            return cls.parseEmails(vendor.get("emails"))
        if "email" in vendor and vendor.get("email"):
            return cls.parseEmails(vendor.get("email"))
        return cls.parseEmails(vendor.get("to_emails", ""))

    @classmethod
    def badEmails(cls, vendor: dict) -> List[str]:
        """Return known bounced or invalid email addresses for a vendor entry."""
        return cls.parseEmails(vendor.get("bad_emails", []))

    @classmethod
    def extraCc(
        cls, category: dict, vendor: dict, sender_email: str = ""
    ) -> List[str]:
        """Merge category-level and vendor-level extra CC addresses."""
        excl_sender = (sender_email or cls.GMAIL_USER).strip().lower()
        merged = cls.parseEmails(
            category.get("extra_cc", [])
        ) + cls.parseEmails(vendor.get("extra_cc", []))
        out: List[str] = []
        for addr in merged:
            if addr not in out and addr.lower() != excl_sender:
                out.append(addr)
        return out

    @staticmethod
    def cleanSubjLabel(vendor: dict) -> str:
        """Compute concise vendor label for per-vendor outbound subject lines."""
        if vendor.get("subject_vendor"):
            return str(vendor["subject_vendor"]).strip()
        raw = str(vendor.get("name", "")).strip()
        cleaned = re.sub(r"\s*\([^)]{10,}\)", "", raw).strip()
        cleaned = re.split(r"\s+(?:&|/)\s+", cleaned)[0].strip()
        return cleaned or raw

    @classmethod
    def mergeCc(
        cls,
        base_cc: str,
        extra_cc_list: List[str],
        exclude_addrs: List[str],
        sender_email: str = "",
    ) -> str:
        """Combine base CC and extra CC addresses excluding To, bad, and self."""
        excl_sender = (sender_email or cls.GMAIL_USER).strip().lower()
        return common_mail.MimeCodec.mergeCc(
            base_cc, extra_cc_list, exclude_addrs, sender_email=excl_sender
        )

    @classmethod
    def bomMeta(
        cls, record: dict, config: Optional[core.ProjectConfig] = None
    ) -> dict:
        """Return BOM IDs, USD/CAD baselines, and description for a record."""
        rfq_id = str(record.get("rfq_id", ""))
        baselines = (
            config.package_baselines
            if config is not None
            else (record.get("package_baselines") or {})
        )
        prefer_cfg = bool(
            config is not None
            and getattr(config, "bom_source", "")
            and isinstance(baselines, dict)
            and rfq_id in baselines
        )
        if prefer_cfg:
            return cls._hydrateBaseline(baselines[rfq_id], rfq_id, record)
        if record.get("bom_meta_override"):
            meta = dict(record["bom_meta_override"])
            meta.setdefault("baseline_usd", 0)
            meta.setdefault("baseline_cad", 0)
            return meta
        if isinstance(baselines, dict) and rfq_id in baselines:
            return cls._hydrateBaseline(baselines[rfq_id], rfq_id, record)
        return {
            "bom_ids": rfq_id,
            "baseline_usd": 0,
            "baseline_cad": 0,
            "desc": record.get("category_title", rfq_id),
        }

    @staticmethod
    def _hydrateBaseline(entry: dict, rfq_id: str, record: dict) -> dict:
        """Populate default keys on a matched package baseline dictionary."""
        found = dict(entry)
        found.setdefault("bom_ids", rfq_id)
        found.setdefault("baseline_usd", 0)
        found.setdefault("baseline_cad", 0)
        found.setdefault("desc", record.get("category_title", rfq_id))
        return found

    @classmethod
    def serializeMime(cls, msg: EmailMessage) -> bytes:
        """Serialize EmailMessage with max_line_length 998 for clean headers."""
        return common_mail.MimeCodec.serializeMime(msg)

    @classmethod
    def buildMessage(
        cls,
        spec: Mapping[str, Any],
        clock_fn: Callable[[], float] = time.time,
    ) -> EmailMessage:
        """Build unfolded RFC 5322 multipart EmailMessage from a plain DTO."""
        eff_spec = dict(spec)
        if not str(eff_spec.get("from_addr") or "").strip():
            eff_spec["from_addr"] = cls.SENDER_DISPLAY
        if not str(eff_spec.get("id_domain") or "").strip():
            eff_spec["id_domain"] = "hq.example.com"
        return common_mail.MimeCodec.buildMessage(eff_spec, clock_fn=clock_fn)

    @classmethod
    def _validateMimeOpsec(
        cls, record: dict, cfg: Optional[core.ProjectConfig]
    ) -> None:
        """Validate record subject and bodies against outbound OPSEC rules."""
        has_rec_forbid = "forbidden_outbound_substrings" in record
        rec_forbidden = tuple(
            record.get("forbidden_outbound_substrings") or ()
        )
        if cfg is not None:
            cfg.validateOutbound(
                subject=record.get("subject", ""),
                plain_body=record.get("plain_body", ""),
                html_body=record.get("html_body", ""),
                context_label=record.get("key", ""),
                override_forbidden=rec_forbidden if has_rec_forbid else None,
            )
        elif rec_forbidden:
            temp_cfg = core.ProjectConfig(
                project_slug=str(record.get("project_slug") or "project"),
                forbidden_outbound_substrings=rec_forbidden,
            )
            temp_cfg.validateOutbound(
                subject=record.get("subject", ""),
                plain_body=record.get("plain_body", ""),
                html_body=record.get("html_body", ""),
                context_label=record.get("key", ""),
            )

    @classmethod
    def createMime(
        cls,
        record: dict,
        target_emails: List[str],
        config: Optional[core.ProjectConfig] = None,
    ) -> EmailMessage:
        """Build validated multipart plain+HTML MIME email for target_emails."""
        cls._validateMimeOpsec(record, config)
        sender_email = str(
            record.get("sender_email")
            or (config.gmail_user if config else cls.GMAIL_USER)
        )
        sender_display = str(
            record.get("sender_display")
            or (config.sender_display if config else cls.SENDER_DISPLAY)
        )
        msg_domain = str(
            record.get("message_id_domain")
            or (config.message_id_domain if config else "hq.example.com")
        )
        project_slug = str(
            record.get("project_slug")
            or (config.project_slug if config else "")
        ).strip()
        emit_legacy = bool(
            config.emit_legacy_hcip_headers
            if config is not None
            else record.get("emit_legacy_hcip_headers", False)
        )
        cc_str = cls.mergeCc(
            record.get("cc", ""),
            record.get("extra_cc", []),
            target_emails + record.get("bad_emails", []),
            sender_email=sender_email,
        )
        headers: Dict[str, str] = {"X-WMC-RFQ-Key": record["key"]}
        if project_slug:
            headers["X-WMC-Project"] = project_slug
        if emit_legacy:
            headers["X-HCIP-RFQ-Key"] = record["key"]
        return cls.buildMessage(
            {
                "from_addr": sender_display,
                "to": target_emails,
                "cc": cc_str,
                "subject": record["subject"],
                "plain_body": record["plain_body"],
                "html_body": record["html_body"],
                "id_prefix": record["rfq_ref_id"].lower(),
                "id_domain": msg_domain,
                "headers": headers,
            }
        )

    @classmethod
    def externalQuery(
        cls,
        configured_emails: List[str],
        vendor_domains: List[str],
        gmail_label: str = "",
    ) -> str:
        """Build Gmail X-GM-RAW query string for external organic threads."""
        terms: List[str] = []
        for dom in vendor_domains:
            terms.extend([f"from:{dom}", f"to:{dom}", f"cc:{dom}"])
        for addr in configured_emails:
            terms.extend([f"from:{addr}", f"to:{addr}", f"cc:{addr}"])
        if not terms:
            lbl = gmail_label or "WMC-RFQ"
            return f"label:{lbl}"
        return f"({' OR '.join(dict.fromkeys(terms))})"

    @staticmethod
    def previewExists(out_dir: Path, record: dict) -> bool:
        """Return True when both .txt and .html preview files exist for record."""
        key = record["key"]
        return (out_dir / f"{key}.txt").exists() and (
            out_dir / f"{key}.html"
        ).exists()

    @classmethod
    def writePreviews(
        cls, out_dir: Path, record: dict, overwrite: bool = False
    ) -> bool:
        """Write local .txt and .html RFQ previews; return True if written."""
        out_dir.mkdir(parents=True, exist_ok=True)
        if cls.previewExists(out_dir, record) and not overwrite:
            return False
        key = record["key"]
        (out_dir / f"{key}.txt").write_text(
            f"To: {record['to']}\nCc: {record['effective_cc']}\n"
            f"Phone: {record['phones']}\nSubject: {record['subject']}\n\n"
            f"{record['plain_body']}",
            encoding="utf-8",
        )
        (out_dir / f"{key}.html").write_text(
            record["html_body"], encoding="utf-8"
        )
        return True
