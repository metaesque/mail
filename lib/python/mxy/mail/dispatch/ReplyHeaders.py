from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.core import mail as common_mail  # MimeCodec
from mxy.mail import catalog  # MimeBuilder, PackageCatalog
from mxy.mail import core  # ProjectConfig, StateStore
from mxy.mail import message  # HtmlRenderer
from mxy.mail import status  # SummaryStore

"""Threaded reply-all header builder, subject forker, and draft validator."""

"""Threaded reply-all header builder, subject forker, and draft validator."""

from email.message import EmailMessage
import email.utils
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # ProjectConfig, StateStore
from mxy.mail import message  # HtmlRenderer
from mxy.mail import status  # SummaryStore


class ReplyHeaders:
    """Computes leak-safe reply headers, forked subjects, and validated drafts."""

    VALID_QUOTE_SCOPES = {"full", "partial", "pending_rom", "declined"}

    def __init__(
        self,
        config: Optional[core.ProjectConfig] = None,
        renderer: Optional[message.HtmlRenderer] = None,
    ) -> None:
        """Bind campaign configuration and Gmail HTML prose renderer."""
        self.config = config or core.ProjectConfig()
        self.renderer = renderer or message.HtmlRenderer(
            sender_email=self.config.gmail_user,
            signature_exact_matches=self.config.signature_exact_matches,
            signature_prefix_matches=self.config.signature_prefix_matches,
            ref_labels=(self.config.ref_label, "RFQ Reference", "Reference"),
        )

    @staticmethod
    def collectBurst(msgs: List[dict]) -> List[dict]:
        """Return messages since the last WADE_OUTBOUND message for burst CCs."""
        if not msgs:
            return []
        for idx in range(len(msgs) - 1, -1, -1):
            if msgs[idx].get("direction") == "WADE_OUTBOUND":
                return msgs[idx : ]
        return msgs[-4 : ]

    @staticmethod
    def _parseAddrs(raw_val: Any) -> List[str]:
        """Extract deduplicated lowercase email addresses via MimeCodec."""
        return common_mail.MimeCodec.parseEmails(raw_val)

    @staticmethod
    def _isForeignTo(
        outbound_to: Sequence[str],
        sender_email: str,
        allowed_addrs: Set[str],
        allowed_domains: Set[str],
        primary_set: Optional[Set[str]] = None,
    ) -> bool:
        """Return True when outbound To spans foreign or multiple domains."""
        return common_mail.MimeCodec.isForeignTo(
            outbound_to,
            sender_email,
            allowed_addrs=tuple(allowed_addrs),
            allowed_domains=tuple(allowed_domains),
            primary_set=tuple(primary_set) if primary_set else None,
        )

    @staticmethod
    def _allowedEmailsAndDomains(record: dict) -> Tuple[Set[str], Set[str]]:
        """Return configured allowed email addresses and domains on record."""
        pkg = catalog.PackageCatalog
        cfg_emails = set(
            pkg.parseEmails(
                record.get("configured_emails") or record.get("to", "")
            )
        )
        allowed_doms = {
            addr.split("@", 1)[1] for addr in cfg_emails if "@" in addr
        }
        allowed_doms.update(pkg.parseDomains(record.get("vendor_domains", [])))
        allowed_doms.update(pkg.parseDomains(record.get("extra_domains", [])))
        return cfg_emails, allowed_doms

    @classmethod
    def isMultiVendorTo(
        cls,
        outbound_to_addrs: List[str],
        record: dict,
        primary_set: Optional[Set[str]] = None,
    ) -> bool:
        """Return True when WADE_OUTBOUND To spans foreign vendors or domains."""
        sender = str(
            record.get("sender_email") or catalog.MimeBuilder.GMAIL_USER
        ).lower()
        policy = core.IdentityPolicy.fromConfig(extra_addresses=(sender,))
        ext_to = policy.filterExternalAddrs(outbound_to_addrs)
        if not ext_to:
            return False
        cfg_emails, allowed_doms = cls._allowedEmailsAndDomains(record)
        return cls._isForeignTo(
            ext_to, sender, cfg_emails, allowed_doms, primary_set
        )

    @classmethod
    def normalizeReplyTargets(
        cls,
        last_msg: Optional[Mapping[str, Any]],
        sender_email: str,
        fallback_to: Any,
        base_cc: Any = (),
        extra_cc: Any = (),
        excluded_addrs: Sequence[str] = (),
        allowed_addrs: Sequence[str] = (),
        allowed_domains: Sequence[str] = (),
        to_override: Optional[object] = None,
        burst_msgs: Optional[Sequence[Mapping[str, Any]]] = None,
    ) -> Tuple[str, str]:
        """Compute campaign-agnostic leak-safe (To, Cc) headers from DTOs."""
        return common_mail.MimeCodec.normalizeReplyTargets(
            last_msg,
            sender_email,
            fallback_to,
            base_cc=base_cc,
            extra_cc=extra_cc,
            excluded_addrs=excluded_addrs,
            allowed_addrs=allowed_addrs,
            allowed_domains=allowed_domains,
            to_override=to_override,
            burst_msgs=burst_msgs,
        )

    @staticmethod
    def _cleanFirstPartyMsg(
        msg: Optional[dict], policy: core.IdentityPolicy
    ) -> Optional[dict]:
        """Normalize direction and strip first-party outbound To addrs."""
        if not isinstance(msg, dict):
            return msg
        cleaned = dict(msg)
        raw_dir = str(cleaned.get("direction") or "").strip().upper()
        if raw_dir in ("OUTBOUND", "INBOUND"):
            eff_dir = raw_dir
        else:
            eff_dir = policy.classifyDirection(
                cleaned, existing_direction=raw_dir
            )
            cleaned["direction"] = eff_dir
        if eff_dir in ("WADE_OUTBOUND", "OUTBOUND") and cleaned.get("to"):
            ext_to = policy.filterExternalAddrs(cleaned.get("to"))
            cleaned["to"] = ", ".join(ext_to)
        return cleaned

    @classmethod
    def buildReplyAll(
        cls,
        last_msg: Optional[dict],
        record: dict,
        entry_extra_cc: Optional[List[str]] = None,
        to_override: Optional[object] = None,
        burst_msgs: Optional[List[dict]] = None,
    ) -> Tuple[str, str]:
        """Compute leak-safe (To, Cc) headers for a threaded reply."""
        sender = str(
            record.get("sender_email") or catalog.MimeBuilder.GMAIL_USER
        ).lower()
        policy = core.IdentityPolicy.fromConfig(extra_addresses=(sender,))
        extra = cls._parseAddrs(record.get("extra_cc", [])) + cls._parseAddrs(
            entry_extra_cc or []
        )
        cfg_emails, allowed_doms = cls._allowedEmailsAndDomains(record)
        clean_last = cls._cleanFirstPartyMsg(last_msg, policy)
        clean_burst = (
            [
                m
                for m in (
                    cls._cleanFirstPartyMsg(item, policy)
                    for item in burst_msgs
                )
                if m is not None
            ]
            if burst_msgs is not None
            else None
        )
        return cls.normalizeReplyTargets(
            clean_last,
            sender,
            record["to"],
            record.get("cc", ""),
            extra,
            record.get("bad_emails", []),
            tuple(cfg_emails),
            tuple(allowed_doms),
            to_override=to_override,
            burst_msgs=clean_burst,
        )

    @staticmethod
    def ensureRePrefix(subject_str: str) -> str:
        """Ensure subject_str begins with Re: without duplicating prefixes."""
        return common_mail.MimeCodec.ensureRePrefix(subject_str)

    @classmethod
    def normalizeReplySpec(
        cls,
        msgs: Sequence[Mapping[str, Any]],
        fallback_subject: str = "",
        subject_override: Optional[object] = None,
        fork_label: str = "",
        noise_directions: Sequence[str] = ("BOUNCE_DSN", "VENDOR_OOO"),
    ) -> Dict[str, Optional[str]]:
        """Normalize campaign-agnostic subject, In-Reply-To, and References."""
        return common_mail.MimeCodec.normalizeReplySpec(
            msgs,
            fallback_subject=fallback_subject,
            subject_override=subject_override,
            fork_label=fork_label,
            noise_directions=noise_directions,
        )

    @classmethod
    def resolveSubjectRefs(
        cls,
        record: dict,
        msgs: Sequence[dict],
        subj_override: Optional[object] = None,
    ) -> Tuple[str, Optional[str], Optional[str]]:
        """Resolve (subject, in_reply_to, references) for active or silent threads."""
        has_in = any(
            isinstance(m, dict) and m.get("direction") == "VENDOR_INBOUND"
            for m in (msgs or ())
        )
        skip_fork = has_in or bool(record.get("external_thread")) or core.StateStore.isOutreach(record)
        fork_label = "" if skip_fork else str(
            record.get("subject_vendor")
            or catalog.MimeBuilder.cleanSubjLabel({"name": record.get("vendor_name", "")})
        ).strip()
        spec = cls.normalizeReplySpec(
            msgs, str(record.get("subject") or ""), subj_override, fork_label
        )
        return str(spec["subject"] or ""), spec["in_reply_to"], spec["references"]

    def buildReplyMime(
        self,
        rec: dict,
        key: str,
        to_addr: str,
        cc_str: str,
        subj: str,
        plain_body: str,
        html_body: str,
        target_id: str = "",
        in_reply_to: Optional[str] = None,
        refs: Optional[str] = None,
        tag_kind: str = "reply",
    ) -> EmailMessage:
        """Construct an unfolded threaded reply or nudge EmailMessage."""
        cfg = self.config
        headers: Dict[str, str] = {"X-WMC-Project": cfg.project_slug, "X-WMC-RFQ-Key": key}
        if cfg.emit_legacy_hcip_headers:
            headers["X-HCIP-RFQ-Key"] = key
        if target_id:
            headers["X-WMC-Reply-Target"] = target_id
            if cfg.emit_legacy_hcip_headers:
                headers["X-HCIP-Reply-Target"] = target_id
        return catalog.MimeBuilder.buildMessage(
            {
                "from_addr": str(rec.get("sender_display") or cfg.sender_display),
                "to": to_addr,
                "cc": cc_str,
                "subject": subj,
                "plain_body": plain_body,
                "html_body": html_body,
                "in_reply_to": in_reply_to or "",
                "references": refs if (in_reply_to and refs is not None) else "",
                "id_prefix": f"{cfg.message_id_prefix}-{tag_kind}-{key}",
                "id_domain": cfg.message_id_domain,
                "headers": headers,
            }
        )

    def _validateUpsertPolicies(
        self, contacts_raw: List[Any]
    ) -> Dict[str, Tuple[str, ...]]:
        """Validate contacts_to_upsert entries and return simulated OPSEC bans."""
        cfg = self.config
        pkg = catalog.PackageCatalog
        strip_md = getattr(self.renderer, "stripMd", None) or getattr(
            self.renderer, "strip_md_formatting"
        )
        to_html = getattr(self.renderer, "markdownToHtml", None) or getattr(
            self.renderer, "markdown_to_gmail_html"
        )
        simulated: Dict[str, Tuple[str, ...]] = {}
        for idx, c_item in enumerate(contacts_raw, 1):
            if not isinstance(c_item, dict):
                raise ValueError(f"contacts_to_upsert[{idx}] must be an object.")
            raw_cat = str(
                c_item.get("primary_category") or c_item.get("category") or ""
            ).strip()
            norm_cat = cfg.validateCategory(raw_cat)
            raw_name = str(c_item.get("name") or "").strip()
            if not raw_name:
                raise ValueError(f"contacts_to_upsert[{idx}] is missing 'name'.")
            roles = [
                cfg.validateCategory(r) for r in pkg.parseRoles(c_item.get("roles"))
            ]
            c_slug = pkg.normalizeSlug(str(c_item.get("slug") or raw_name))
            c_key = pkg.personKey(c_slug, str(c_item.get("key_override") or ""))
            raw_tier = c_item.get("opsec_tier")
            exp_tier = (
                int(raw_tier)
                if isinstance(raw_tier, int) and not isinstance(raw_tier, bool)
                else None
            )
            policy = cfg.resolvePolicy(
                primary_category=norm_cat,
                roles=roles,
                nda_signed=bool(c_item.get("nda_signed", False)),
                explicit_opsec_tier=exp_tier,
                extra_forbidden=c_item.get("forbidden_outbound_substrings") or (),
            )
            simulated[c_key] = policy["forbidden_outbound_substrings"]
            init_subj = str(c_item.get("initial_subject") or "").strip()
            init_md = str(
                c_item.get("initial_markdown") or c_item.get("initial_body") or ""
            ).strip()
            if init_subj or init_md:
                cfg.validateOutbound(
                    subject=init_subj,
                    plain_body=strip_md(init_md),
                    html_body=to_html(init_md),
                    context_label=c_key,
                    override_forbidden=policy["forbidden_outbound_substrings"],
                )
        return simulated

    def _validateReplyEntries(
        self,
        replies_raw: List[Any],
        draft_file: Path,
        known_keys: Set[str],
        rec_dict: Dict[str, dict],
        simulated: Dict[str, Tuple[str, ...]],
        unknown_keys: List[str],
    ) -> None:
        """Validate replies_to_stage entries against known keys and OPSEC bans."""
        strip_md = getattr(self.renderer, "stripMd", None) or getattr(
            self.renderer, "strip_md_formatting"
        )
        to_html = getattr(self.renderer, "markdownToHtml", None) or getattr(
            self.renderer, "markdown_to_gmail_html"
        )
        for idx, entry in enumerate(replies_raw, 1):
            if not isinstance(entry, dict):
                raise ValueError(f"replies_to_stage[{idx}] must be an object.")
            key = str(entry.get("rfq_key") or "").strip()
            if not key or key not in known_keys:
                unknown_keys.append(key or f"<empty replies_to_stage[{idx}]>")
                continue
            md_reply = str(entry.get("reply_markdown") or "").strip()
            if not md_reply:
                raise ValueError(
                    f"Empty 'reply_markdown' for '{key}' in {draft_file}."
                )
            rec_forbid = (
                simulated[key]
                if key in simulated
                else tuple(
                    (rec_dict.get(key) or {}).get("forbidden_outbound_substrings")
                    or ()
                )
            )
            self.config.validateOutbound(
                subject=str(entry.get("subject_override") or ""),
                plain_body=strip_md(md_reply),
                html_body=to_html(md_reply),
                context_label=key,
                override_forbidden=rec_forbid if rec_forbid else None,
            )

    @classmethod
    def _validateQuoteEntries(
        cls,
        quotes_raw: List[Any],
        known_keys: Set[str],
        unknown_keys: List[str],
    ) -> None:
        """Validate quotes_extracted scope enums and item_quotes maps."""
        for idx, q_entry in enumerate(quotes_raw, 1):
            if not isinstance(q_entry, dict):
                raise ValueError(f"quotes_extracted[{idx}] must be an object.")
            key = str(q_entry.get("rfq_key") or "").strip()
            if not key or key not in known_keys:
                unknown_keys.append(key or f"<empty quotes_extracted[{idx}]>")
                continue
            raw_scope = q_entry.get("quote_scope")
            if raw_scope is not None:
                norm_scope = str(raw_scope).strip().lower()
                if norm_scope not in cls.VALID_QUOTE_SCOPES:
                    raise ValueError(
                        f"Invalid quote_scope {raw_scope!r} for '{key}'; "
                        f"expected one of {sorted(cls.VALID_QUOTE_SCOPES)}."
                    )
            raw_iq = q_entry.get("item_quotes")
            if raw_iq is None:
                continue
            if not isinstance(raw_iq, dict):
                raise ValueError(
                    f"'item_quotes' for '{key}' must be an object mapping "
                    "item_num -> amount."
                )
            for iq_k, iq_v in raw_iq.items():
                try:
                    inum = int(str(iq_k).strip())
                except ValueError as exc:
                    raise ValueError(
                        f"Invalid item_quotes key {iq_k!r} for '{key}' "
                        "(must be integer item #)."
                    ) from exc
                if (
                    inum < 1
                    or not isinstance(iq_v, (int, float))
                    or isinstance(iq_v, bool)
                ):
                    raise ValueError(
                        f"Invalid item_quotes value {iq_v!r} on item #{inum} "
                        f"for '{key}'."
                    )

    def _validateFactsAndSummaries(
        self,
        facts_raw: List[Any],
        summaries_list: List[dict],
        known_keys: Set[str],
        rec_dict: Dict[str, dict],
        simulated: Dict[str, Tuple[str, ...]],
        unknown_keys: List[str],
    ) -> List[dict]:
        """Validate facts_extracted and thread_summaries against known keys."""
        for idx, f_entry in enumerate(facts_raw, 1):
            if not isinstance(f_entry, dict):
                raise ValueError(f"facts_extracted[{idx}] must be an object.")
            key = str(f_entry.get("rfq_key") or f_entry.get("key") or "").strip()
            if not key or key not in known_keys:
                unknown_keys.append(key or f"<empty facts_extracted[{idx}]>")

        valid_sums: List[dict] = []
        for idx, s_entry in enumerate(summaries_list, 1):
            key = str(s_entry.get("rfq_key") or s_entry.get("key") or "").strip()
            if not key or key not in known_keys:
                unknown_keys.append(key or f"<empty thread_summaries[{idx}]>")
                continue
            rec_forbid = (
                simulated[key]
                if key in simulated
                else tuple(
                    (rec_dict.get(key) or {}).get("forbidden_outbound_substrings")
                    or ()
                )
            )
            valid_sums.append(
                status.SummaryStore.validateEntry(
                    s_entry,
                    config=self.config,
                    override_forbidden=rec_forbid if rec_forbid else None,
                )
            )
        return valid_sums

    def validateFullDraft(
        self, draft_file: Path, all_records: List[dict]
    ) -> Dict[str, List[dict]]:
        """Validate project_slug, rfq_key membership, upserts, and OPSEC pre-IMAP."""
        if not draft_file.exists():
            raise FileNotFoundError(f"Draft payload file not found: {draft_file}")
        cfg = self.config
        parse_fn = getattr(self.renderer, "parseDraftFile", None) or getattr(
            self.renderer, "parse_draft_payload_file"
        )
        payload = parse_fn(draft_file)
        if not isinstance(payload, dict):
            raise ValueError(
                f"Draft payload in {draft_file} must be a JSON object stamped with "
                f'"project_slug": "{cfg.project_slug}".'
            )
        actual_slug = str(payload.get("project_slug") or "").strip()
        if actual_slug != cfg.project_slug:
            raise ValueError(
                f"Cross-project guard rejected {draft_file}: expected "
                f'"project_slug": "{cfg.project_slug}", found {actual_slug!r}.'
            )

        replies_raw = payload.get("replies_to_stage", [])
        quotes_raw = payload.get("quotes_extracted", [])
        contacts_raw = payload.get("contacts_to_upsert", [])
        facts_raw = payload.get("facts_extracted", [])
        if not all(
            isinstance(x, list)
            for x in (replies_raw, quotes_raw, contacts_raw, facts_raw)
        ):
            raise ValueError(
                f"Malformed {draft_file}: 'replies_to_stage', 'quotes_extracted', "
                "'contacts_to_upsert', and 'facts_extracted' must be lists."
            )
        summaries_list = status.SummaryStore.normalizeInput(
            payload.get("thread_summaries", [])
        )
        rec_dict = {r["key"]: r for r in all_records}
        simulated = self._validateUpsertPolicies(contacts_raw)
        known_keys = set(rec_dict.keys()) | set(simulated.keys())
        unknown_keys: List[str] = []

        self._validateReplyEntries(
            replies_raw, draft_file, known_keys, rec_dict, simulated, unknown_keys
        )
        self._validateQuoteEntries(quotes_raw, known_keys, unknown_keys)
        valid_sums = self._validateFactsAndSummaries(
            facts_raw, summaries_list, known_keys, rec_dict, simulated, unknown_keys
        )
        if unknown_keys:
            joined = ", ".join(dict.fromkeys(unknown_keys))
            raise ValueError(
                f"Unknown rfq_key(s) for project '{cfg.project_slug}' "
                f"in {draft_file}: {joined}"
            )
        return {
            "replies_to_stage": replies_raw,
            "quotes_extracted": quotes_raw,
            "contacts_to_upsert": contacts_raw,
            "facts_extracted": facts_raw,
            "thread_summaries": valid_sums,
        }

    def validateDraft(
        self, draft_file: Path, all_records: List[dict]
    ) -> Tuple[List[dict], List[dict]]:
        """Validate draft_file pre-IMAP; return (replies_to_stage, quotes)."""
        parsed = self.validateFullDraft(draft_file, all_records)
        return parsed["replies_to_stage"], parsed["quotes_extracted"]
