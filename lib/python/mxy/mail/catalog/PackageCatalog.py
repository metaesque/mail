"""Project-agnostic RFQ package, vendor, and outreach record catalog."""

import datetime
from email.message import EmailMessage
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from mxy.mail import core  # ProjectConfig
from mxy.mail import message  # HtmlRenderer

from .MimeBuilder import MimeBuilder
from .ShardLoader import ShardLoader


def _computeDefaultDeadline(ref_date: Optional[datetime.date] = None) -> str:
    """Return closest Monday strictly more than four days after ref_date."""
    base = ref_date or datetime.date.today()
    days_ahead = (7 - base.weekday()) % 7 or 7
    if days_ahead <= 4:
        days_ahead += 7
    target = base + datetime.timedelta(days=days_ahead)
    return f"{target.strftime('%A, %B')} {target.day}, {target.year}"


class PackageCatalog:
    """Compiles rfq_config, template, vendors, and shards into RFQ records."""

    GMAIL_USER = MimeBuilder.GMAIL_USER
    GMAIL_CC = ""
    SENDER_DISPLAY = MimeBuilder.SENDER_DISPLAY
    GMAIL_LABEL = ""
    DEFAULT_QUOTE_DEADLINE = _computeDefaultDeadline()
    CONSUMER_AND_SELF_DOMAINS = MimeBuilder.CONSUMER_AND_SELF_DOMAINS
    UNFOLDED_SMTP_POLICY = MimeBuilder.UNFOLDED_SMTP_POLICY

    def __init__(
        self,
        renderer: Optional[message.HtmlRenderer] = None,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind HTML renderer and campaign configuration instance."""
        self.config = config or core.ProjectConfig()
        self.renderer = renderer or message.HtmlRenderer(
            sender_email=self.config.gmail_user,
            signature_exact_matches=self.config.signature_exact_matches,
            signature_prefix_matches=self.config.signature_prefix_matches,
            ref_labels=(self.config.ref_label, "RFQ Reference", "Reference"),
        )

    @staticmethod
    def defaultDeadline(ref_date: Optional[datetime.date] = None) -> str:
        """Return closest Monday strictly more than four days after ref_date."""
        return _computeDefaultDeadline(ref_date)

    @staticmethod
    def shortItemLabel(
        raw_item: str, fallback_num: int, max_len: int = 72
    ) -> str:
        """Extract concise scope title from a full RFQ item line."""
        cleaned = re.sub(r"\*\*", "", str(raw_item or "")).strip()
        cleaned = re.sub(
            r"^Item\s+\d+\s*(?:-\s*)?", "", cleaned, flags=re.IGNORECASE
        ).strip()
        if ":" in cleaned:
            head = cleaned.split(":", 1)[0].strip()
            if len(head) >= 4:
                cleaned = head
        if not cleaned:
            return f"Item {fallback_num}"
        if len(cleaned) > max_len:
            stop = max_len - 3
            return cleaned[ : stop].rstrip() + "..."
        return cleaned

    @classmethod
    def normalizeBomItems(
        cls,
        cat: dict,
        all_items: Sequence[str],
        baseline_val: float = 0.0,
        currency: str = "USD",
    ) -> List[dict]:
        """Build 1-based per-item Predicted BOM metadata aligned to items."""
        is_cad = str(currency or "USD").strip().upper() == "CAD"
        raw_bom = cat.get("bom_items") if isinstance(cat, dict) else None
        by_num: Dict[int, dict] = {}
        if isinstance(raw_bom, list):
            for idx, entry in enumerate(raw_bom, 1):
                if isinstance(entry, dict):
                    try:
                        num = int(entry.get("item_num", idx))
                    except (TypeError, ValueError):
                        num = idx
                    by_num[num] = entry

        out: List[dict] = []
        total = len(all_items)
        for idx, item_text in enumerate(all_items, 1):
            exp = by_num.get(idx, {})
            p_key, b_key = (
                ("predicted_cad", "baseline_cad")
                if is_cad
                else ("predicted_usd", "baseline_usd")
            )
            raw_p = exp.get(p_key) if exp.get(p_key) is not None else exp.get(b_key)
            if raw_p is None and exp.get("predicted") is not None:
                raw_p = exp.get("predicted")
            pred_val: Optional[float] = None
            if isinstance(raw_p, (int, float)) and not isinstance(raw_p, bool):
                pred_val = float(raw_p)
            elif total == 1 and not by_num and baseline_val and baseline_val > 0:
                pred_val = float(baseline_val)
            short_lbl = str(exp.get("short_label") or exp.get("label") or "").strip()
            out.append(
                {
                    "item_num": idx,
                    "bom_id": str(exp.get("bom_id") or exp.get("bom_ids") or "").strip(),
                    "short_label": short_lbl or cls.shortItemLabel(item_text, idx),
                    "full_text": str(item_text),
                    "predicted_amount": pred_val,
                }
            )
        return out

    @staticmethod
    def extractBodyTmpl(template_text: str) -> str:
        """Strip header metadata lines above 'Dear ' from rfq_template.txt."""
        lines = template_text.splitlines()
        body_start = 0
        for idx, line in enumerate(lines):
            if line.strip().startswith("Dear "):
                body_start = idx
                break
        return "\n".join(lines[body_start : ])

    @staticmethod
    def personKey(slug_or_name: str, key_override: str = "") -> str:
        """Return category-free person__slug key unless key_override is set."""
        return ShardLoader.personKey(slug_or_name, key_override)

    @staticmethod
    def parseRoles(raw_roles: Any) -> List[str]:
        """Normalize comma-delimited or iterable roles into category slugs."""
        return ShardLoader.parseRoles(raw_roles)

    @staticmethod
    def filterByCategory(
        records: Sequence[dict], category: Optional[str]
    ) -> List[dict]:
        """Filter records where normalized category matches primary or roles."""
        return ShardLoader.filterByCategory(records, category)

    @staticmethod
    def filterByRegex(
        records: Sequence[dict], pattern: Optional[str]
    ) -> List[dict]:
        """Filter records matching pattern on any identifier field or metadata."""
        return ShardLoader.filterByRegex(records, pattern)

    @staticmethod
    def bomMeta(
        record: dict, config: Optional[core.ProjectConfig] = None
    ) -> dict:
        """Return BOM IDs, USD/CAD baselines, and description for a record."""
        return MimeBuilder.bomMeta(record, config=config)

    @staticmethod
    def createMime(
        record: dict,
        target_emails: List[str],
        config: Optional[core.ProjectConfig] = None,
    ) -> EmailMessage:
        """Build validated multipart plain+HTML MIME email for target_emails."""
        return MimeBuilder.createMime(record, target_emails, config=config)

    @staticmethod
    def writePreviews(
        out_dir: Path, record: dict, overwrite: bool = False
    ) -> bool:
        """Write local .txt and .html RFQ previews; return True if written."""
        return MimeBuilder.writePreviews(out_dir, record, overwrite=overwrite)

    def buildContacts(
        self,
        contacts_dir: Optional[Path],
        self_test: bool = False,
        cc_override: Optional[str] = None,
        existing_keys: Optional[Sequence[str]] = None,
    ) -> List[dict]:
        """Load per-category contacts/*.json shards into validated records."""
        return ShardLoader(
            renderer=self.renderer, config=self.config
        ).buildContacts(
            contacts_dir,
            self_test=self_test,
            cc_override=cc_override,
            existing_keys=existing_keys,
        )

    def _resolveCategoryBom(
        self, cat: dict
    ) -> Tuple[Optional[dict], float]:
        """Resolve category BOM metadata override and item baseline scalar."""
        cfg = self.config
        rfq_id = cat["rfq_id"]
        override: Optional[dict] = None
        if getattr(cfg, "bom_source", "") and rfq_id in cfg.package_baselines:
            base = cfg.package_baselines[rfq_id]
            override = {
                "bom_ids": base.get("bom_ids", rfq_id),
                "baseline_usd": base.get("baseline_usd", 0),
                "baseline_cad": base.get("baseline_cad", 0),
                "desc": base.get("desc", cat["category_title"]),
            }
        elif any(k in cat for k in ("baseline_usd", "baseline_cad", "bom_ids")):
            override = {
                "bom_ids": cat.get("bom_ids", rfq_id),
                "baseline_usd": cat.get("baseline_usd", 0),
                "baseline_cad": cat.get("baseline_cad", 0),
                "desc": cat.get("bom_desc", cat["category_title"]),
            }
        elif rfq_id in cfg.package_baselines:
            base = cfg.package_baselines[rfq_id]
            override = {
                "bom_ids": base.get("bom_ids", rfq_id),
                "baseline_usd": base.get("baseline_usd", 0),
                "baseline_cad": base.get("baseline_cad", 0),
                "desc": base.get("desc", cat["category_title"]),
            }
        scalar = 0.0
        if override is not None:
            raw_b = (
                override.get("baseline_cad")
                if cfg.currency == "CAD"
                else override.get("baseline_usd")
            )
            if isinstance(raw_b, (int, float)) and not isinstance(raw_b, bool):
                scalar = float(raw_b)
        return override, scalar

    def _renderVendorProse(
        self,
        cat: dict,
        v: dict,
        pkg_ctx: Dict[str, Any],
        vendor_items: List[str],
        to_str: str,
        eff_cc_disp: str,
        rfq_ref_id: str,
        external_thread: bool,
    ) -> Tuple[str, str, str, str, bool]:
        """Render and OPSEC-validate vendor subject, plain body, and HTML."""
        cfg = self.config
        cat_title = v.get("category_title_override", cat["category_title"])
        eff_sender = v.get("sender_company_override", pkg_ctx["sender_company"])
        subj_lbl = MimeBuilder.cleanSubjLabel(v)
        if v.get("subject_override"):
            subject = str(v["subject_override"]).strip()
        elif external_thread:
            subject = f"{cat_title} ({eff_sender})"
        else:
            subject = cfg.formatSubject(
                category_title=cat_title,
                sender_company=eff_sender,
                vendor_subj_label=subj_lbl,
            )
        if pkg_ctx["self_test"]:
            subject = f"[SELF-TEST -> {v['name']}] {subject}"

        items_blk = "\n".join(
            f"* {self.renderer.boldLeadIn(it)}" for it in vendor_items
        )
        spec_notes = v.get(
            "special_notes_override", cat.get("special_notes", "")
        ).strip()
        spec_blk = (
            f"\n{self.renderer.boldLeadIn(spec_notes)}\n" if spec_notes else ""
        )
        md_body = pkg_ctx["body_template"].format(
            to_emails=to_str,
            cc_emails=eff_cc_disp,
            phones=v.get("phones", "—"),
            category_title=cat_title,
            sender_company=eff_sender,
            greeting=v.get("greeting", v["name"]),
            delivery_zone=v.get(
                "delivery_zone_override",
                cat.get("delivery_zone", "Southern Alberta"),
            ),
            delivery_window=v.get(
                "delivery_window_override", cat.get("delivery_window", "2027")
            ),
            quote_deadline=pkg_ctx["effective_deadline"],
            rfq_ref_id=rfq_ref_id,
            items_block=items_blk,
            special_notes_block=spec_blk,
        )
        omit_ref = bool(v.get("omit_ref_footer", external_thread))
        if not omit_ref and rfq_ref_id not in md_body:
            md_body = md_body.rstrip() + f"\n{cfg.formatRefFooter(rfq_ref_id)}\n"
        if pkg_ctx["self_test"]:
            md_body = (
                f"**[SELF-TEST MODE - Real Vendor To: {to_str} | "
                f"Cc: {eff_cc_disp} | Phone: {v.get('phones', '-')}]**\n\n"
                + md_body
            )
        plain_b = self.renderer.stripMd(md_body)
        html_b = self.renderer.markdownToHtml(md_body)
        if not external_thread:
            cfg.validateOutbound(
                subject=subject,
                plain_body=plain_b,
                html_body=html_b,
                context_label=f"{cat['rfq_id']}__{v['vendor_slug']}",
            )
        return subject, plain_b, html_b, subj_lbl, omit_ref

    def _buildVendorRecord(
        self, cat: dict, v: dict, pkg_ctx: Dict[str, Any]
    ) -> dict:
        """Compile a single BOM vendor entry into a validated RFQ record."""
        cfg = self.config
        mb = MimeBuilder
        all_items = pkg_ctx["all_items"]
        ext_thread = bool(v.get("external_thread", cat.get("external_thread", False)))
        if "item_indices" in v and v["item_indices"] is not None:
            scoped = [
                int(i) for i in v["item_indices"] if 1 <= int(i) <= len(all_items)
            ]
            v_items = self.renderer.renumberItems([all_items[i - 1] for i in scoped])
        else:
            scoped = list(range(1, len(all_items) + 1))
            v_items = list(all_items)

        base_name = f"{cat['rfq_id']}__{v['vendor_slug']}"
        ref_id = cfg.formatRefId(base_name)
        bad_list = mb.badEmails(v)
        cfg_emails = [a for a in mb.vendorEmails(v) if a not in bad_list]
        extra_cc = mb.extraCc(cat, v, sender_email=cfg.gmail_user)
        all_addrs = sorted(set(cfg_emails + bad_list + extra_cc))
        inferred = {
            a.split("@")[-1]
            for a in all_addrs
            if "@" in a and a.split("@")[-1] not in self.CONSUMER_AND_SELF_DOMAINS
        }
        v_domains = sorted(
            inferred | set(pkg_ctx["cat_domains"] + mb.parseDomains(v.get("extra_domains", [])))
        )
        raw_q = str(v.get("thread_query", "")).strip()
        eff_q = raw_q or (
            mb.externalQuery(cfg_emails + extra_cc, v_domains, gmail_label=cfg.gmail_label)
            if ext_thread
            else ""
        )
        eff_cc = mb.mergeCc(
            pkg_ctx["cc_base"], extra_cc, cfg_emails + bad_list, sender_email=cfg.gmail_user
        )
        subj, plain_b, html_b, subj_lbl, omit_ref = self._renderVendorProse(
            cat, v, pkg_ctx, v_items, ", ".join(cfg_emails), eff_cc, ref_id, ext_thread
        )
        v_prim = cfg.normalizeCategory(
            str(v.get("primary_category") or pkg_ctx["cat_primary"] or "vendor")
        )
        v_roles = list(dict.fromkeys([v_prim, *ShardLoader.parseRoles(v.get("roles", []))]))
        self_test = pkg_ctx["self_test"]
        actual_to = [cfg.gmail_user] if self_test else cfg_emails
        p_to = cfg_emails[0] if cfg_emails else (bad_list[0] if bad_list else "")
        eng = str(
            v.get("engineering_notes")
            or v.get("v11_engineering_notes")
            or v.get("v10_engineering_notes")
            or pkg_ctx["cat_eng"]
        ).strip()
        cat_title = v.get("category_title_override", cat["category_title"])
        eff_sender = v.get("sender_company_override", pkg_ctx["sender_company"])
        rec = {
            "key": base_name, "slug": str(v["vendor_slug"]),
            "vendor_slug": str(v["vendor_slug"]), "is_contact_shard": False,
            "primary_category": v_prim, "roles": v_roles, "mode": "rfq",
            "omit_ref_footer": omit_ref, "has_initial_outreach": not ext_thread,
            "person_id": str(v.get("person_id") or "").strip(),
            "organization": v["name"], "contact_name": v["name"],
            "opsec_tier": int(v.get("opsec_tier", 1)),
            "nda_signed": bool(v.get("nda_signed", False)),
            "draft_prompt_rules": cfg.draft_prompt_rules,
            "project_slug": cfg.project_slug,
            "emit_legacy_hcip_headers": cfg.emit_legacy_hcip_headers,
            "forbidden_outbound_substrings": cfg.forbidden_outbound_substrings,
            "rfq_ref_id": ref_id, "ref_prefix": cfg.ref_prefix,
            "ref_label": cfg.ref_label, "subject_prefix": cfg.subject_prefix,
            "sender_email": cfg.gmail_user, "sender_display": cfg.sender_display,
            "message_id_domain": cfg.message_id_domain, "rfq_id": cat["rfq_id"],
            "sender_company": eff_sender, "package_category_title": pkg_ctx["pkg_title"],
            "category_title": cat_title, "vendor_name": v["name"],
            "subject_vendor": subj_lbl, "greeting": v.get("greeting", v["name"]),
            "to": ", ".join(actual_to), "configured_emails": actual_to,
            "bad_emails": bad_list, "extra_cc": [] if self_test else extra_cc,
            "all_known_emails": all_addrs, "vendor_domains": v_domains,
            "external_thread": ext_thread, "thread_query": eff_q,
            "opsec_note": str(v.get("opsec_note", cat.get("opsec_note", ""))).strip(),
            "engineering_notes": eng, "v10_engineering_notes": eng,
            "bom_meta_override": v.get("bom_meta_override", pkg_ctx["bom_override"]),
            "package_baselines": cfg.package_baselines, "cc": pkg_ctx["cc_base"],
            "effective_cc": pkg_ctx["cc_base"] if self_test else eff_cc,
            "primary_to": p_to, "phones": v.get("phones", "—"), "subject": subj,
            "all_package_items": all_items, "scoped_item_numbers": scoped,
            "bom_items": pkg_ctx["bom_items"], "vendor_items": v_items,
            "plain_body": plain_b, "html_body": html_b,
        }
        rec["msg"] = (
            self.createMime(rec, actual_to, config=cfg)
            if (actual_to and not ext_thread)
            else EmailMessage(policy=self.UNFOLDED_SMTP_POLICY)
        )
        return rec

    def buildMessages(
        self,
        template_path: Path,
        json_path: Path,
        override_company: Optional[str] = None,
        self_test: bool = False,
        quote_deadline: str = "",
        cc_addr: Optional[str] = None,
        include_contacts: bool = True,
        contacts_dir: Optional[Path] = None,
    ) -> List[dict]:
        """Compile all package, vendor, and optional contact shard records."""
        if not template_path.exists():
            sys.exit(f"ERROR: Missing RFQ template file at: {template_path}")
        if not json_path.exists():
            sys.exit(f"ERROR: Missing RFQ vendor configuration file at: {json_path}")

        cfg = self.config
        eff_deadline = quote_deadline or cfg.default_deadline or self.defaultDeadline()
        cc_base = cfg.gmail_cc if cc_addr is None else cc_addr
        body_tmpl = self.extractBodyTmpl(
            template_path.read_text(encoding="utf-8")
        ).replace(
            "received on or before Monday, November 16, 2026",
            "received **on or before {quote_deadline}**",
        )
        categories = json.loads(json_path.read_text(encoding="utf-8"))
        records: List[dict] = []
        for cat in categories:
            sender_co = (
                override_company
                if (override_company and "Ag-Energy" in cat["sender_company"])
                else cat["sender_company"]
            )
            bom_override, base_scalar = self._resolveCategoryBom(cat)
            all_items = [str(it) for it in (cat.get("items") or [])]
            pkg_ctx = {
                "sender_company": sender_co,
                "bom_override": bom_override,
                "all_items": all_items,
                "bom_items": self.normalizeBomItems(
                    cat, all_items, baseline_val=base_scalar, currency=cfg.currency
                ),
                "pkg_title": str(cat.get("category_title") or cat["rfq_id"]).strip(),
                "cat_domains": MimeBuilder.parseDomains(cat.get("extra_domains", [])),
                "cat_eng": str(
                    cat.get("engineering_notes")
                    or cat.get("v11_engineering_notes")
                    or cat.get("v10_engineering_notes")
                    or ""
                ).strip(),
                "cat_primary": cfg.normalizeCategory(
                    str(cat.get("primary_category") or "vendor")
                ),
                "body_template": body_tmpl,
                "effective_deadline": eff_deadline,
                "cc_base": cc_base,
                "self_test": self_test,
            }
            for vendor in cat["vendors"]:
                records.append(self._buildVendorRecord(cat, vendor, pkg_ctx))

        if include_contacts:
            c_dir = Path(contacts_dir) if contacts_dir is not None else (json_path.parent / "contacts")
            cc_ov = cc_addr if (cc_addr is not None and cc_addr != cfg.gmail_cc) else None
            records.extend(
                self.buildContacts(
                    c_dir,
                    self_test=self_test,
                    cc_override=cc_ov,
                    existing_keys=[r["key"] for r in records],
                )
            )
        return records

    # Collaborator and backward-compatible snake_case bindings.
    normalizeSlug = staticmethod(ShardLoader.normalizeSlug)
    compileRegex = staticmethod(ShardLoader.compileRegex)
    parseShard = staticmethod(ShardLoader.parseShard)
    parseEmails = staticmethod(MimeBuilder.parseEmails)
    parseDomains = staticmethod(MimeBuilder.parseDomains)
    vendorEmails = staticmethod(MimeBuilder.vendorEmails)
    badEmails = staticmethod(MimeBuilder.badEmails)
    extraCc = staticmethod(MimeBuilder.extraCc)
    cleanSubjLabel = staticmethod(MimeBuilder.cleanSubjLabel)
    mergeCc = staticmethod(MimeBuilder.mergeCc)
    serializeMime = staticmethod(MimeBuilder.serializeMime)
    externalQuery = staticmethod(MimeBuilder.externalQuery)
    previewExists = staticmethod(MimeBuilder.previewExists)

    default_quote_deadline = defaultDeadline
    normalize_person_slug = normalizeSlug
    format_person_key = personKey
    parse_role_list = parseRoles
    filter_records_by_category = filterByCategory
    compile_only_regex = compileRegex
    filter_records_by_regex = filterByRegex
    extract_short_item_label = shortItemLabel
    normalize_package_bom_items = normalizeBomItems
    parse_email_address_list = parseEmails
    parse_domain_list = parseDomains
    extract_vendor_emails = vendorEmails
    extract_bad_emails = badEmails
    extract_extra_cc = extraCc
    clean_vendor_subject_label = cleanSubjLabel
    merge_cc_string = mergeCc
    get_bom_meta_for_record = bomMeta
    serialize_mime_unfolded = serializeMime
    create_mime_message_for_recipients = createMime
    build_default_external_query = externalQuery
    extract_body_template = extractBodyTmpl
    parse_contact_shard_payload = parseShard
    build_contact_records = buildContacts
    build_messages = buildMessages
    preview_files_exist = previewExists
    write_preview_files_for_record = writePreviews
