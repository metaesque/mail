"""Human-gated Mode B EMAIL_DRAFT JSON exporter for RFQ replies and nudges."""

import json
from pathlib import Path
import re
import time
from typing import (
    Any,
    Callable,
    ClassVar,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import message  # HtmlRenderer
from mxy.mail import status  # Reporter

from .ReplyHeaders import ReplyHeaders


class EmailDraftExporter:
    """Formats OPSEC-validated RFQ drafts as standalone Mode B EMAIL_DRAFT blocks."""

    DEFAULT_STAGE_MODE: ClassVar[str] = "imap_or_eml"
    VALID_STAGE_MODES: ClassVar[Tuple[str, ...]] = ("imap_or_eml", "imap", "eml")
    ALLOWED_KEYS: ClassVar[Tuple[str, ...]] = (
        "account",
        "to",
        "cc",
        "subject",
        "body_md",
        "in_reply_to",
        "references",
        "slug",
        "forbidden_terms",
        "stage_mode",
    )
    FORBIDDEN_KEYS: ClassVar[Tuple[str, ...]] = (
        "send",
        "auto_send",
        "autosend",
        "smtp",
        "smtp_host",
        "smtp_port",
        "smtp_user",
        "smtp_password",
        "expunge",
        "auto_yolo",
    )
    _SLUG_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
    )

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        renderer: Optional[message.HtmlRenderer] = None,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind workspace paths, state store, prose renderer, and campaign config."""
        self.paths = paths
        self.store = store
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self.renderer = renderer or message.HtmlRenderer(
            sender_email=self.config.gmail_user,
            signature_exact_matches=self.config.signature_exact_matches,
            signature_prefix_matches=self.config.signature_prefix_matches,
            ref_labels=(self.config.ref_label, "RFQ Reference", "Reference"),
        )

    @classmethod
    def normalizeSlug(cls, raw_slug: str, prefix: str = "rfq") -> str:
        """Normalize an arbitrary key into a safe <=64-char EMAIL_DRAFT slug."""
        base = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw_slug or "").strip())
        base = base.strip("_.-")
        if not base:
            base = re.sub(r"[^A-Za-z0-9]+", "", prefix) or "draft"
        if not base[0].isalnum():
            base = f"d_{base}"
        return base[:64]

    @staticmethod
    def _parseAddrs(raw_val: Any, field: str, required: bool) -> List[str]:
        """Parse and validate email addresses from string or sequence input."""
        if raw_val is None or raw_val == "":
            if required:
                raise ValueError(f"EMAIL_DRAFT field '{field}' is required.")
            return []
        if isinstance(raw_val, str):
            raw_items = [p.strip() for p in raw_val.split(",") if p.strip()]
        elif isinstance(raw_val, (list, tuple, set)):
            raw_items = [str(p).strip() for p in raw_val if str(p).strip()]
        else:
            raise ValueError(
                f"EMAIL_DRAFT field '{field}' must be a string or list."
            )
        addrs = catalog.PackageCatalog.parseEmails(raw_items)
        if required and not addrs:
            raise ValueError(
                f"EMAIL_DRAFT field '{field}' requires a valid email address."
            )
        for addr in addrs:
            if "@" not in addr or "\r" in addr or "\n" in addr:
                raise ValueError(f"Invalid email in '{field}': {addr!r}")
        return addrs

    @staticmethod
    def _parseReferences(raw_refs: Any) -> List[str]:
        """Normalize References header string or list into Message-ID tokens."""
        if raw_refs is None:
            return []
        if isinstance(raw_refs, str):
            return [tok.strip() for tok in raw_refs.split() if tok.strip()]
        if isinstance(raw_refs, (list, tuple)):
            return [str(tok).strip() for tok in raw_refs if str(tok).strip()]
        raise ValueError("EMAIL_DRAFT 'references' must be a string or list.")

    @classmethod
    def _cleanOneLine(cls, raw: Any) -> str:
        """Collapse line breaks and replace backticks in single-line fields."""
        text = str(raw or "").replace("\x60", "'")
        return re.sub(r"[\r\n]+", " ", text).strip()

    @classmethod
    def buildPayload(
        cls,
        to_addrs: Any,
        subject: str,
        body_md: str,
        cc_addrs: Any = None,
        account: str = "",
        in_reply_to: Optional[str] = None,
        references: Any = None,
        slug: str = "",
        stage_mode: str = DEFAULT_STAGE_MODE,
        forbidden_terms: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """Build a schema-validated, zero-backtick EMAIL_DRAFT JSON dictionary."""
        to_list = cls._parseAddrs(to_addrs, "to", required=True)
        cc_list = cls._parseAddrs(cc_addrs, "cc", required=False)
        clean_subj = cls._cleanOneLine(subject)
        if not clean_subj:
            raise ValueError("EMAIL_DRAFT requires a non-empty single-line subject.")
        clean_body = message.HtmlRenderer.sanitizeProse(str(body_md or "")).replace(
            "\x60", "'"
        ).strip()
        if not clean_body:
            raise ValueError("EMAIL_DRAFT requires a non-empty body_md.")
        mode = str(stage_mode or cls.DEFAULT_STAGE_MODE).strip().lower()
        if mode not in cls.VALID_STAGE_MODES:
            raise ValueError(
                f"EMAIL_DRAFT stage_mode must be one of {cls.VALID_STAGE_MODES}."
            )
        payload: Dict[str, Any] = {}
        clean_acct = cls._cleanOneLine(account)
        if clean_acct:
            payload["account"] = clean_acct
        payload["to"] = to_list
        if cc_list:
            payload["cc"] = cc_list
        payload["subject"] = clean_subj
        payload["body_md"] = clean_body
        clean_irt = cls._cleanOneLine(in_reply_to)
        if clean_irt:
            payload["in_reply_to"] = clean_irt
        refs_list = cls._parseReferences(references)
        if refs_list:
            payload["references"] = refs_list
        if str(slug or "").strip():
            norm_slug = cls.normalizeSlug(slug)
            if not cls._SLUG_RE.match(norm_slug):
                raise ValueError(f"Invalid EMAIL_DRAFT slug: {slug!r}")
            payload["slug"] = norm_slug
        dedup_forb = list(
            dict.fromkeys(
                cls._cleanOneLine(term)
                for term in forbidden_terms
                if cls._cleanOneLine(term)
            )
        )
        if dedup_forb:
            payload["forbidden_terms"] = dedup_forb
        payload["stage_mode"] = mode
        return payload

    @classmethod
    def formatBlock(cls, payload: Mapping[str, Any]) -> str:
        """Validate allowlisted keys and render one standalone EMAIL_DRAFT block."""
        for key in sorted(payload.keys()):
            low = str(key).strip().lower()
            if low in cls.FORBIDDEN_KEYS or "smtp" in low:
                raise ValueError(
                    f"Forbidden EMAIL_DRAFT key {key!r}: SMTP/auto-send disallowed."
                )
            if key not in cls.ALLOWED_KEYS:
                raise ValueError(f"Unknown EMAIL_DRAFT key: {key!r}")
        normalized = cls.buildPayload(
            to_addrs=payload.get("to"),
            subject=str(payload.get("subject") or ""),
            body_md=str(payload.get("body_md") or ""),
            cc_addrs=payload.get("cc"),
            account=str(payload.get("account") or ""),
            in_reply_to=payload.get("in_reply_to"),
            references=payload.get("references"),
            slug=str(payload.get("slug") or ""),
            stage_mode=str(payload.get("stage_mode") or cls.DEFAULT_STAGE_MODE),
            forbidden_terms=payload.get("forbidden_terms") or (),
        )
        raw_json = json.dumps(normalized, indent=2, ensure_ascii=False).replace(
            "\x60", "'"
        )
        return f"[EMAIL_DRAFT]\n{raw_json}\n[/EMAIL_DRAFT]"

    @classmethod
    def formatBlocks(cls, payloads: Sequence[Mapping[str, Any]]) -> str:
        """Render zero or more EMAIL_DRAFT payloads separated by blank lines."""
        if not payloads:
            return ""
        return "\n\n".join(cls.formatBlock(p) for p in payloads) + "\n"

    @staticmethod
    def _nonNoiseMsgs(t_st: Mapping[str, Any]) -> List[dict]:
        """Return chronological thread messages excluding bounces and OOOs."""
        return [
            m
            for m in sorted(
                (t_st.get("messages") or {}).values(),
                key=lambda x: x["timestamp"],
            )
            if m.get("direction") not in ("BOUNCE_DSN", "VENDOR_OOO")
        ]

    def _effectiveForbidden(self, rec: Mapping[str, Any]) -> Tuple[str, ...]:
        """Return active forbidden outbound terms for rec or campaign config."""
        rec_forb = tuple(rec.get("forbidden_outbound_substrings") or ())
        if rec_forb:
            return rec_forb
        return tuple(getattr(self.config, "forbidden_outbound_substrings", ()) or ())

    def exportReplies(
        self,
        all_records: List[dict],
        state: dict,
        draft_file: Path,
        stage_mode: str = DEFAULT_STAGE_MODE,
    ) -> Dict[str, Any]:
        """Validate draft_file offline and export reply EMAIL_DRAFT blocks."""
        hdrs = ReplyHeaders(config=self.config, renderer=self.renderer)
        full_payload = hdrs.validateFullDraft(draft_file, all_records)
        rec_dict = {r["key"]: r for r in all_records}
        payloads: List[Dict[str, Any]] = []

        for entry in full_payload["replies_to_stage"]:
            key = entry["rfq_key"]
            rec = rec_dict[key]
            md_reply = entry["reply_markdown"]
            omit_ref = bool(
                rec.get(
                    "omit_ref_footer",
                    rec.get("external_thread", False)
                    or core.StateStore.isOutreach(rec),
                )
            )
            if not omit_ref and rec["rfq_ref_id"] not in md_reply:
                md_reply = (
                    md_reply.rstrip()
                    + f"\n{self.config.formatRefFooter(rec['rfq_ref_id'])}\n"
                )
            t_st = core.StateStore.initThreadState(state, rec)
            msgs = self._nonNoiseMsgs(t_st)
            last_msg = msgs[-1] if msgs else None
            extra_cc = catalog.PackageCatalog.parseEmails(
                entry.get("extra_cc") or entry.get("cc") or []
            )
            to_addr, cc_str = ReplyHeaders.buildReplyAll(
                last_msg,
                rec,
                entry_extra_cc=extra_cc,
                to_override=entry.get("to_override"),
                burst_msgs=ReplyHeaders.collectBurst(msgs),
            )
            subj, irt, refs = ReplyHeaders.resolveSubjectRefs(
                rec, msgs, subj_override=entry.get("subject_override")
            )
            plain_b = self.renderer.stripMd(md_reply)
            html_b = self.renderer.markdownToHtml(md_reply)
            rec_forb = tuple(rec.get("forbidden_outbound_substrings") or ())
            self.config.validateOutbound(
                subject=subj,
                plain_body=plain_b,
                html_body=html_b,
                context_label=key,
                override_forbidden=rec_forb if rec_forb else None,
            )
            payloads.append(
                self.buildPayload(
                    to_addrs=to_addr,
                    cc_addrs=cc_str,
                    subject=subj,
                    body_md=md_reply,
                    account=self.config.gmail_user,
                    in_reply_to=irt,
                    references=refs,
                    slug=f"reply-{key}",
                    stage_mode=stage_mode,
                    forbidden_terms=self._effectiveForbidden(rec),
                )
            )
        return {
            "count": len(payloads),
            "payloads": payloads,
            "text": self.formatBlocks(payloads),
            "draft_file": str(draft_file),
        }

    def exportNudges(
        self,
        records: List[dict],
        state: dict,
        ledger: dict,
        nudge_md_fn: Callable[[dict, str], str],
        stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS,
        limit: Optional[int] = None,
        now_ts: Optional[float] = None,
        stage_mode: str = DEFAULT_STAGE_MODE,
    ) -> Dict[str, Any]:
        """Compile stalled follow-up threads offline into EMAIL_DRAFT blocks."""
        reporter = status.Reporter(self.paths, self.store, config=self.config)
        eff_now = float(now_ts if now_ts is not None else time.time())
        quotes_dict: Dict[str, dict] = (ledger or {}).get("quotes") or {}
        payloads: List[Dict[str, Any]] = []

        for rec in records:
            if rec.get("external_thread") or core.StateStore.isOutreach(rec):
                continue
            key = rec["key"]
            t_st = core.StateStore.initThreadState(state, rec)
            eff_st = core.StateStore.offlineStatus(state, key, t_st)
            calls = core.StateStore.loadVendorLogs(
                self.paths.vendorThreadsDir / key
            )
            timing = reporter.computeTiming(
                t_st,
                calls,
                sent_date_str=str((state.get("sent") or {}).get(key) or ""),
                now_ts=eff_now,
            )
            q_scope = reporter.inferScope(
                rec, quotes_dict.get(key), currency=self.config.currency
            )
            urg = reporter.classifyUrgency(
                rec, eff_st, timing, q_scope, stalled_days=stalled_days
            )
            if not urg["is_stalled"]:
                continue
            if limit is not None and len(payloads) >= limit:
                break
            msgs = self._nonNoiseMsgs(t_st)
            last_msg = msgs[-1] if msgs else None
            to_addr, cc_str = ReplyHeaders.buildReplyAll(
                last_msg, rec, burst_msgs=ReplyHeaders.collectBurst(msgs)
            )
            subj, irt, refs = ReplyHeaders.resolveSubjectRefs(rec, msgs)
            nudge_md = nudge_md_fn(rec, timing["last_touch_date"])
            plain_b = self.renderer.stripMd(nudge_md)
            html_b = self.renderer.markdownToHtml(nudge_md)
            rec_forb = tuple(rec.get("forbidden_outbound_substrings") or ())
            self.config.validateOutbound(
                subject=subj,
                plain_body=plain_b,
                html_body=html_b,
                context_label=key,
                override_forbidden=rec_forb if rec_forb else None,
            )
            payloads.append(
                self.buildPayload(
                    to_addrs=to_addr,
                    cc_addrs=cc_str,
                    subject=subj,
                    body_md=nudge_md,
                    account=self.config.gmail_user,
                    in_reply_to=irt,
                    references=refs,
                    slug=f"nudge-{key}",
                    stage_mode=stage_mode,
                    forbidden_terms=self._effectiveForbidden(rec),
                )
            )
        return {
            "count": len(payloads),
            "payloads": payloads,
            "text": self.formatBlocks(payloads),
        }
