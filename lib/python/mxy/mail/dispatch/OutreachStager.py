"""Portal-safe RFQ contact shard upserter and human-gated draft stager."""

import json
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import catalog  # ContactUpserter, MimeBuilder, PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import message  # HtmlRenderer

from .CallWorkflow import CallWorkflow
from .DraftClient import DraftClient


def _commonCls(pkg: Any, name: str) -> Any:
    """Resolve a mxy.core subpackage export whether module or class."""
    obj = getattr(pkg, name)
    return getattr(obj, name, obj)


class OutreachStager:
    """Upserts validated contacts and stages human-gated outreach drafts."""

    DO_NOT_INGEST_RE = re.compile(r"DO[-_\s]?NOT[-_\s]?INGEST", re.IGNORECASE)
    DTAG_STRIP_RE = re.compile(r"\s*\[D\d+[A-Za-z0-9_-]*\]")
    STAGE_MODES = frozenset({"none", "local", "imap"})

    def __init__(
        self,
        paths: core.Paths,
        config: Optional[core.ProjectConfig] = None,
        upsert_mgr: Optional[catalog.ContactUpserter] = None,
        store: Optional[core.StateStore] = None,
        renderer: Optional[message.HtmlRenderer] = None,
        imap_factory: Optional[Callable[[], Any]] = None,
        clock_fn: Callable[[], float] = time.time,
        draft_client: Optional[DraftClient] = None,
    ) -> None:
        """Bind RFQ workspace paths, strictest-union OPSEC config, and seams."""
        self.paths = paths
        cfg_path = self._pathAttr("configPath", "config_path")
        self.config = config or core.ProjectConfig.load(
            cfg_path, domain_project=paths.domain_project
        )
        self.upsert_mgr = upsert_mgr or catalog.ContactUpserter(
            paths=self.paths, config=self.config
        )
        self.store = store or core.StateStore(
            paths=self.paths, config=self.config
        )
        self.renderer = renderer or message.HtmlRenderer(
            sender_email=self.config.gmail_user,
            signature_exact_matches=self.config.signature_exact_matches,
            signature_prefix_matches=self.config.signature_prefix_matches,
            ref_labels=(self.config.ref_label,),
        )
        self._imap_factory = imap_factory
        self._clock_fn = clock_fn
        self._draft_client = draft_client

    def _pathAttr(self, camel_name: str, snake_name: str = "") -> Path:
        """Resolve a Paths property or method across camel and snake names."""
        raw = getattr(self.paths, camel_name, None)
        if raw is None and snake_name:
            raw = getattr(self.paths, snake_name)
        resolved = raw() if callable(raw) else raw
        return Path(resolved)

    @classmethod
    def sanitizeText(cls, raw_value: Any, allow_newlines: bool = False) -> str:
        """Normalize names, strip backticks/D-tags, reject DO-NOT-INGEST."""
        text = str(raw_value if raw_value is not None else "")
        if cls.DO_NOT_INGEST_RE.search(text):
            raise ValueError(
                "DO-NOT-INGEST content is forbidden in counterparty records."
            )
        wade_mid = "Wade " + "Martin " + "Holst"
        paige_alt = "Paige " + "Fletcher"
        cleaned = (
            text.replace("\x60", "")
            .replace("\u2014", " - ")
            .replace("\u2013", "-")
            .replace(wade_mid, "Wade Holst")
            .replace(paige_alt, "Paige Holst")
        )
        cleaned = cls.DTAG_STRIP_RE.sub("", cleaned)
        if allow_newlines:
            lines = [
                re.sub(r"[ \t]+", " ", ln).rstrip()
                for ln in cleaned.splitlines()
            ]
            return "\n".join(lines).strip()
        return re.sub(r"\s+", " ", cleaned).strip()

    def resolvePolicy(
        self,
        primary_category: str,
        roles: Sequence[str] = (),
        nda_signed: bool = False,
        opsec_tier: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Resolve strictest-union ProjectConfig OPSEC policy across roles."""
        norm_cat = core.ProjectConfig.validateCategory(primary_category)
        norm_roles = [
            core.ProjectConfig.validateCategory(r)
            for r in catalog.PackageCatalog.parseRoles(roles)
        ]
        return self.config.resolvePolicy(
            primary_category=norm_cat,
            roles=norm_roles,
            nda_signed=bool(nda_signed),
            explicit_opsec_tier=opsec_tier,
        )

    def validateOpsec(
        self,
        primary_category: str,
        roles: Sequence[str] = (),
        nda_signed: bool = False,
        opsec_tier: Optional[int] = None,
        subject: str = "",
        markdown_body: str = "",
        context_label: str = "portal_outreach",
    ) -> Dict[str, Any]:
        """Validate outbound subject and Markdown body against OPSEC rules."""
        policy = self.resolvePolicy(
            primary_category=primary_category,
            roles=roles,
            nda_signed=nda_signed,
            opsec_tier=opsec_tier,
        )
        clean_subj = self.sanitizeText(subject, allow_newlines=False)
        clean_md = message.HtmlRenderer.sanitizeProse(
            self.sanitizeText(markdown_body, allow_newlines=True)
        )
        md_to_html = getattr(self.renderer, "markdownToHtml", None) or getattr(
            self.renderer, "markdown_to_gmail_html"
        )
        strip_md = getattr(self.renderer, "stripMd", None) or getattr(
            self.renderer, "strip_md_formatting"
        )
        html_body = md_to_html(clean_md) if clean_md else ""
        plain_body = strip_md(clean_md) if clean_md else ""

        union_forbidden = list(
            policy.get("forbidden_outbound_substrings")
            or policy.get("forbidden_substrings")
            or ()
        )
        self.config.validateOutbound(
            subject=clean_subj,
            plain_body=plain_body,
            html_body=html_body,
            context_label=context_label,
            extra_forbidden=union_forbidden,
        )
        return {
            "policy": policy,
            "subject": clean_subj,
            "markdown_body": clean_md,
            "plain_body": plain_body,
            "html_body": html_body,
        }

    def gmailUrl(
        self,
        contact_key: str,
        name: str,
        emails: Sequence[str],
        thread_query: str = "",
        state: Optional[Mapping[str, Any]] = None,
    ) -> str:
        """Build account-scoped Gmail URL for an upserted contact record."""
        load_state = getattr(self.store, "loadState", None) or getattr(
            self.store, "load_local_state"
        )
        eff_state = dict(state) if isinstance(state, Mapping) else load_state()
        raw_threads = eff_state.get("threads")
        threads = raw_threads if isinstance(raw_threads, Mapping) else {}
        cand = threads.get(contact_key)
        t_st = dict(cand) if isinstance(cand, Mapping) else None
        record_stub = {
            "key": contact_key,
            "vendor_name": name,
            "name": name,
            "emails": list(emails),
            "configured_emails": list(emails),
            "thread_query": thread_query,
            "ref_id": self.config.formatRefId(contact_key),
        }
        return CallWorkflow.gmailThreadUrl(
            record_stub, t_st=t_st, gmail_user=self.config.gmail_user
        )

    def _stageLocalFiles(
        self,
        contact_key: str,
        name: str,
        emails: Sequence[str],
        extra_cc: Sequence[str],
        validated: Mapping[str, Any],
    ) -> Dict[str, str]:
        """Write preview files and append entry to draft_output.json."""
        writer = _commonCls(workspace, "AtomicFileWriter")
        out_dir = self._pathAttr("outRfqsDir", "out_rfqs_dir")
        out_dir.mkdir(parents=True, exist_ok=True)
        ref_line = self.config.formatRefFooter(
            self.config.formatRefId(contact_key)
        )
        plain_full = (
            f"{validated['plain_body']}\n\n{ref_line}\n".strip() + "\n"
        )
        html_full = f"{validated['html_body']}\n\x3cp\x3e{ref_line}\x3c/p\x3e\n"
        txt_path = out_dir / f"{contact_key}.txt"
        html_path = out_dir / f"{contact_key}.html"
        writer.write_text_atomic(txt_path, plain_full)
        writer.write_text_atomic(html_path, html_full)

        draft_path = self._pathAttr(
            "draftOutputPath", "default_draft_output_path"
        )
        existing: Dict[str, Any] = {}
        if draft_path.is_file():
            try:
                loaded = json.loads(draft_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    existing = loaded
            except (OSError, ValueError):
                existing = {}
        replies = [
            dict(r)
            for r in (existing.get("replies_to_stage") or ())
            if isinstance(r, Mapping) and r.get("rfq_key") != contact_key
        ]
        replies.append(
            {
                "rfq_key": contact_key,
                "vendor_name": name,
                "to_override": list(emails),
                "extra_cc": list(extra_cc),
                "subject_override": validated["subject"],
                "reply_markdown": validated["markdown_body"],
                "human_gated_send": True,
            }
        )
        payload = {
            "project_slug": self.config.project_slug,
            "replies_to_stage": replies,
            "quotes_extracted": list(existing.get("quotes_extracted") or ()),
        }
        writer.write_json_atomic(draft_path, payload)
        fmt_rel = getattr(self.paths, "formatRel", None) or getattr(
            self.paths, "format_rel"
        )
        return {
            "draft_output_path": fmt_rel(draft_path),
            "preview_txt_path": fmt_rel(txt_path),
            "preview_html_path": fmt_rel(html_path),
        }

    def _stageImapDraft(
        self,
        contact_key: str,
        emails: Sequence[str],
        extra_cc: Sequence[str],
        validated: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Append human-gated MIME outreach draft into Drafts or .eml."""
        if not emails:
            raise ValueError(
                "Staging a Gmail IMAP draft requires at least one recipient "
                "email."
            )
        client = self._draft_client
        if client is None:
            if self._imap_factory is None:
                raise RuntimeError(
                    "No imap_factory bound for live [Gmail]/Drafts staging."
                )
            client = DraftClient(
                imap_factory=self._imap_factory,
                clock_fn=self._clock_fn,
                quote_mailbox=False,
            )
        cc_str = catalog.PackageCatalog.mergeCc(
            self.config.gmail_cc,
            list(extra_cc),
            list(emails),
            sender_email=self.config.gmail_user,
        )
        ref_line = self.config.formatRefFooter(
            self.config.formatRefId(contact_key)
        )
        msg = catalog.MimeBuilder.buildMessage(
            {
                "from_addr": self.config.sender_display,
                "to": list(emails),
                "cc": cc_str,
                "subject": validated["subject"],
                "plain_body": f"{validated['plain_body']}\n\n{ref_line}\n",
                "html_body": (
                    f"{validated['html_body']}\n\x3cp\x3e{ref_line}\x3c/p\x3e\n"
                ),
                "date_ts": float(self._clock_fn()),
                "id_prefix": f"{self.config.message_id_prefix}.{contact_key}",
                "id_domain": self.config.message_id_domain,
                "headers": {
                    "X-WMC-Project": self.config.project_slug,
                    "X-WMC-RFQ-Key": contact_key,
                },
            }
        )
        res = client.stageDraft(msg, slug=contact_key)
        if res["mode"] == "eml":
            return {
                "mode": "eml",
                "eml_path": res["eml_path"],
                "fallback_reason": res.get("fallback_reason", ""),
                "message_id": str(msg["Message-ID"]),
            }
        return {
            "mailbox": res["mailbox"],
            "message_id": str(msg["Message-ID"]),
        }

    def _normalizeRequest(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Validate and sanitize raw counterparty upsert/stage request dict."""
        if not isinstance(payload, Mapping):
            raise ValueError("Counterparty payload must be a JSON object.")
        pkg = catalog.PackageCatalog
        category = core.ProjectConfig.validateCategory(
            str(payload.get("category") or "advisor")
        )
        clean_name = self.sanitizeText(payload.get("name") or "")
        if not clean_name:
            raise ValueError("Counterparty name is required.")
        clean_md = self.sanitizeText(
            payload.get("body_markdown")
            or payload.get("initial_markdown")
            or "",
            allow_newlines=True,
        )
        roles = [
            core.ProjectConfig.validateCategory(r)
            for r in pkg.parseRoles(payload.get("roles"))
        ]
        stage_mode = str(payload.get("stage_mode") or "").strip().lower()
        if not stage_mode:
            stage_mode = (
                "local" if (payload.get("stage_draft") or clean_md) else "none"
            )
        if stage_mode not in self.STAGE_MODES:
            raise ValueError(
                f"Unsupported stage_mode {stage_mode!r}; "
                "expected none, local, or imap."
            )
        nda_raw = payload.get("nda_signed")
        tier_raw = payload.get("opsec_tier")
        return {
            "category": category,
            "name": clean_name,
            "org": self.sanitizeText(payload.get("org") or ""),
            "phones": self.sanitizeText(payload.get("phones") or ""),
            "note": self.sanitizeText(
                payload.get("note") or "", allow_newlines=True
            ),
            "opsec_note": self.sanitizeText(
                payload.get("role_target") or payload.get("opsec_note") or ""
            ),
            "subject": self.sanitizeText(
                payload.get("subject") or payload.get("initial_subject") or ""
            ),
            "body_markdown": clean_md,
            "emails": pkg.parseEmails(payload.get("emails")),
            "extra_cc": pkg.parseEmails(payload.get("extra_cc")),
            "roles": roles,
            "nda_signed": bool(nda_raw) if nda_raw is not None else None,
            "opsec_tier": int(tier_raw) if tier_raw is not None else None,
            "stage_mode": stage_mode,
            "person_id": self.sanitizeText(payload.get("person_id") or ""),
            "thread_query": self.sanitizeText(
                payload.get("thread_query") or ""
            ),
            "extra_domains": payload.get("extra_domains"),
            "sender_company": self.sanitizeText(
                payload.get("sender_company") or ""
            ),
            "greeting": self.sanitizeText(payload.get("greeting") or ""),
            "slug": self.sanitizeText(payload.get("slug") or ""),
            "key_override": self.sanitizeText(
                payload.get("key_override") or ""
            ),
        }

    def _executeStaging(
        self,
        stage_mode: str,
        contact_key: str,
        clean_name: str,
        rec_emails: Sequence[str],
        extra_cc: Sequence[str],
        validated: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Run optional local file and IMAP draft staging for validated copy."""
        receipt: Dict[str, Any] = {
            "mode": stage_mode,
            "staged": False,
            "human_gated_send": True,
        }
        if stage_mode not in ("local", "imap"):
            return receipt
        if not validated["subject"] or not validated["markdown_body"]:
            raise ValueError(
                "Staging an outreach draft requires non-empty subject and "
                "body_markdown."
            )
        local_files = self._stageLocalFiles(
            contact_key, clean_name, rec_emails, extra_cc, validated
        )
        receipt.update({"staged": True, **local_files})
        if stage_mode == "imap":
            receipt.update(
                self._stageImapDraft(
                    contact_key, rec_emails, extra_cc, validated
                )
            )
        return receipt

    def _performUpsert(
        self, req: Mapping[str, Any], validated: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Delegate contact shard upsert to ContactUpserter."""
        upsert_fn = getattr(self.upsert_mgr, "upsertContact", None) or getattr(
            self.upsert_mgr, "upsert_contact"
        )
        return upsert_fn(
            category=req["category"],
            name=req["name"],
            org=req["org"],
            emails=req["emails"],
            phones=req["phones"],
            roles=req["roles"],
            person_id=req["person_id"],
            opsec_note=req["opsec_note"],
            opsec_tier=req["opsec_tier"],
            nda_signed=req["nda_signed"],
            note=req["note"],
            initial_subject=validated["subject"],
            initial_markdown=validated["markdown_body"],
            thread_query=req["thread_query"],
            extra_cc=req["extra_cc"],
            extra_domains=req["extra_domains"],
            sender_company=req["sender_company"],
            greeting=req["greeting"],
            slug=req["slug"],
            key_override=req["key_override"],
        )

    def upsertAndStage(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Validate OPSEC, upsert contact shard, and stage outreach draft."""
        req = self._normalizeRequest(payload)
        validated = self.validateOpsec(
            primary_category=req["category"],
            roles=req["roles"],
            nda_signed=bool(req["nda_signed"]),
            opsec_tier=req["opsec_tier"],
            subject=req["subject"],
            markdown_body=req["body_markdown"],
            context_label=f"contact:{req['name']}",
        )
        upserted = self._performUpsert(req, validated)
        contact_key = str(upserted["key"])
        shard_fn = getattr(self.paths, "shardPath", None) or getattr(
            self.paths, "contact_shard_path"
        )
        shard_path = shard_fn(req["category"])
        all_contacts = catalog.PackageCatalog(
            renderer=self.renderer, config=self.config
        ).buildContacts(self._pathAttr("contactsDir", "contacts_dir"))

        load_state = getattr(self.store, "loadState", None) or getattr(
            self.store, "load_local_state"
        )
        state = load_state()
        write_sum = getattr(self.upsert_mgr, "writeSummary", None) or getattr(
            self.upsert_mgr, "write_contacts_summary"
        )
        summary_path = write_sum(all_contacts, state=state)

        rec_emails = req["emails"]
        for rec in all_contacts:
            if rec.get("key") == contact_key:
                rec_emails = list(
                    rec.get("configured_emails")
                    or rec.get("emails")
                    or rec_emails
                )
                break

        staging = self._executeStaging(
            req["stage_mode"],
            contact_key,
            req["name"],
            rec_emails,
            req["extra_cc"],
            validated,
        )
        fmt_rel = getattr(self.paths, "formatRel", None) or getattr(
            self.paths, "format_rel"
        )
        return {
            "ok": True,
            "action": upserted["action"],
            "key": contact_key,
            "primary_category": req["category"],
            "shard_path": fmt_rel(shard_path),
            "contacts_summary_path": fmt_rel(summary_path),
            "gmail_url": self.gmailUrl(
                contact_key=contact_key,
                name=req["name"],
                emails=rec_emails,
                thread_query=req["thread_query"],
                state=state,
            ),
            "staging": staging,
        }
