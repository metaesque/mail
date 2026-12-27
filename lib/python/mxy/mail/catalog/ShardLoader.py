"""Sharded outreach contact loader, slug normalizer, and record filter."""

from email.message import EmailMessage
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Pattern, Sequence, Tuple

from mxy.mail import core  # ProjectConfig
from mxy.mail import message  # HtmlRenderer

from .MimeBuilder import MimeBuilder


class ShardLoader:
    """Loads contacts/*.json shards into OPSEC-validated outreach records."""

    _REGEX_FIELDS = (
        "rfq_id",
        "key",
        "vendor_slug",
        "slug",
        "vendor_name",
        "organization",
        "contact_name",
        "package_category_title",
        "category_title",
        "primary_category",
    )

    def __init__(
        self,
        renderer: Optional[message.HtmlRenderer] = None,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind HTML renderer and project configuration for shard compilation."""
        self.config = config or core.ProjectConfig()
        self.renderer = renderer or message.HtmlRenderer(
            sender_email=self.config.gmail_user,
            signature_exact_matches=self.config.signature_exact_matches,
            signature_prefix_matches=self.config.signature_prefix_matches,
            ref_labels=(self.config.ref_label, "RFQ Reference", "Reference"),
        )

    @staticmethod
    def normalizeSlug(raw_text: str) -> str:
        """Convert a person or entity name into a lowercase underscore slug."""
        raw = str(raw_text or "").strip().lower()
        if raw.startswith("person__"):
            raw = raw[len("person__") :]
        cleaned = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
        return cleaned or "contact"

    @classmethod
    def personKey(cls, slug_or_name: str, key_override: str = "") -> str:
        """Return category-free person__slug key unless key_override is set."""
        override = str(key_override or "").strip()
        if override:
            return override
        return f"person__{cls.normalizeSlug(slug_or_name)}"

    @staticmethod
    def parseRoles(raw_roles: Any) -> List[str]:
        """Normalize comma-delimited or iterable roles into category slugs."""
        if not raw_roles:
            return []
        raw_items = (
            raw_roles
            if isinstance(raw_roles, (list, tuple, set))
            else re.split(r"[,;\s]+", str(raw_roles))
        )
        out: List[str] = []
        for item in raw_items:
            norm = core.ProjectConfig.normalizeCategory(str(item))
            if norm and norm not in out:
                out.append(norm)
        return out

    @classmethod
    def filterByCategory(
        cls, records: Sequence[dict], category: Optional[str]
    ) -> List[dict]:
        """Filter records where normalized category matches primary or roles."""
        if not category or not str(category).strip():
            return list(records)
        want = core.ProjectConfig.normalizeCategory(category)
        matched: List[dict] = []
        for rec in records:
            prim = core.ProjectConfig.normalizeCategory(
                str(rec.get("primary_category") or "vendor")
            )
            roles = [
                core.ProjectConfig.normalizeCategory(str(r))
                for r in (rec.get("roles") or [])
            ]
            if prim == want or want in roles:
                matched.append(rec)
        return matched

    @staticmethod
    def compileRegex(pattern: Optional[str]) -> Optional[Pattern[str]]:
        """Compile case-insensitive regex for --only or raise ValueError."""
        if pattern is None:
            return None
        raw = str(pattern).strip()
        if not raw:
            return None
        try:
            return re.compile(raw, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(
                f"Invalid --only regular expression {raw!r}: {exc}"
            ) from exc

    @classmethod
    def filterByRegex(
        cls, records: Sequence[dict], pattern: Optional[str]
    ) -> List[dict]:
        """Filter records matching pattern on any identifier field or metadata."""
        rx = cls.compileRegex(pattern)
        if rx is None:
            return list(records)
        matched: List[dict] = []
        for rec in records:
            vals = [
                str(rec.get(f) or "").strip()
                for f in cls._REGEX_FIELDS
                if str(rec.get(f) or "").strip()
            ]
            for role in rec.get("roles") or ():
                r_str = str(role or "").strip()
                if r_str:
                    vals.append(r_str)
            if any(rx.search(v) is not None for v in vals):
                matched.append(rec)
            elif vals and rx.search(" | ".join(vals)) is not None:
                matched.append(rec)
        return matched

    @staticmethod
    def parseShard(shard_path: Path) -> Tuple[str, List[dict]]:
        """Parse contacts/category.json shard supporting object or list root."""
        fallback_cat = core.ProjectConfig.normalizeCategory(shard_path.stem)
        raw = json.loads(shard_path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return fallback_cat, [item for item in raw if isinstance(item, dict)]
        if isinstance(raw, dict):
            declared = core.ProjectConfig.normalizeCategory(
                str(raw.get("category") or fallback_cat)
            )
            contacts = raw.get("contacts", [])
            if not isinstance(contacts, list):
                raise ValueError(f"'contacts' in {shard_path} must be a JSON list.")
            return (declared or fallback_cat), [
                c for c in contacts if isinstance(c, dict)
            ]
        raise ValueError(
            f"Contact shard {shard_path} must be a JSON object or list."
        )

    def _resolveContactPolicy(
        self, entry: dict, primary_cat: str
    ) -> Tuple[List[str], bool, Dict[str, Any]]:
        """Validate secondary roles and compute strictest-union OPSEC policy."""
        roles = self.parseRoles(entry.get("roles", []))
        for r_slug in roles:
            self.config.validateCategory(r_slug)
        raw_tier = entry.get("opsec_tier")
        explicit_tier = (
            int(raw_tier)
            if isinstance(raw_tier, int) and not isinstance(raw_tier, bool)
            else None
        )
        nda_signed = bool(entry.get("nda_signed", False))
        contact_forbid = [
            str(x).strip()
            for x in (entry.get("forbidden_outbound_substrings") or [])
            if str(x).strip()
        ]
        policy = self.config.resolvePolicy(
            primary_category=primary_cat,
            roles=roles,
            nda_signed=nda_signed,
            explicit_opsec_tier=explicit_tier,
            extra_forbidden=contact_forbid,
        )
        return list(dict.fromkeys([primary_cat, *roles])), nda_signed, policy

    def _renderInitialOutreach(
        self,
        entry: dict,
        key: str,
        raw_name: str,
        cat_title: str,
        sender_company: str,
        omit_ref_footer: bool,
        rfq_ref_id: str,
        configured_emails: List[str],
        effective_cc_display: str,
        policy: Mapping[str, Any],
        self_test: bool,
    ) -> Tuple[bool, str, str, str]:
        """Render and OPSEC-validate initial outreach subject, plain, and HTML."""
        initial_subj = str(entry.get("initial_subject") or "").strip()
        initial_md = str(
            entry.get("initial_markdown") or entry.get("initial_body") or ""
        ).strip()
        if not (initial_subj and initial_md):
            subj = (
                initial_subj
                or str(entry.get("subject_override") or "").strip()
                or (
                    f"{cat_title} ({sender_company})"
                    if sender_company
                    else f"{cat_title} - {raw_name}"
                )
            )
            return False, subj, "", ""

        subj = (
            f"[SELF-TEST -> {raw_name}] {initial_subj}"
            if self_test
            else initial_subj
        )
        md_body = initial_md
        if not omit_ref_footer and rfq_ref_id not in md_body:
            md_body = (
                md_body.rstrip() + f"\n{self.config.formatRefFooter(rfq_ref_id)}\n"
            )
        if self_test:
            md_body = (
                f"**[SELF-TEST MODE - Real Contact To: {', '.join(configured_emails)} | "
                f"Cc: {effective_cc_display} | Phone: {entry.get('phones', '-')}]**\n\n"
                + md_body
            )
        plain_body = self.renderer.stripMd(md_body)
        html_body = self.renderer.markdownToHtml(md_body)
        self.config.validateOutbound(
            subject=subj,
            plain_body=plain_body,
            html_body=html_body,
            context_label=key,
            override_forbidden=policy["forbidden_outbound_substrings"],
        )
        return True, subj, plain_body, html_body

    def _buildSingleContact(
        self,
        entry: dict,
        shard_path: Path,
        norm_shard_cat: str,
        seen_keys: Dict[str, str],
        self_test: bool,
        cc_override: Optional[str],
    ) -> dict:
        """Compile and validate one contact entry from a category shard."""
        cfg = self.config
        raw_name = str(entry.get("name") or "").strip()
        if not raw_name:
            raise ValueError(f"Contact entry in {shard_path} is missing 'name'.")
        primary_cat = cfg.validateCategory(
            str(entry.get("primary_category") or norm_shard_cat)
        )
        if primary_cat != norm_shard_cat:
            raise ValueError(
                f"Contact '{raw_name}' in {shard_path.name} declares "
                f"primary_category={primary_cat!r} (must live in {primary_cat}.json)."
            )
        slug = self.normalizeSlug(
            str(entry.get("slug") or entry.get("vendor_slug") or raw_name)
        )
        key = self.personKey(slug, str(entry.get("key_override") or ""))
        if key in seen_keys:
            raise ValueError(
                f"Duplicate contact/RFQ key '{key}' in {shard_path.name} "
                f"(already defined in {seen_keys[key]})."
            )
        seen_keys[key] = shard_path.name
        all_roles, nda_signed, policy = self._resolveContactPolicy(
            entry, primary_cat
        )
        return self._assembleContactRecord(
            entry,
            key,
            slug,
            raw_name,
            primary_cat,
            all_roles,
            nda_signed,
            policy,
            self_test,
            cc_override,
        )

    def _resolveContactRouting(
        self,
        entry: dict,
        policy: Mapping[str, Any],
        cc_override: Optional[str],
    ) -> Dict[str, Any]:
        """Resolve active emails, inferred domains, and CC strings for contact."""
        cfg = self.config
        mb = MimeBuilder
        base_cc = (
            cc_override
            if cc_override is not None
            else str(entry.get("gmail_cc", policy["gmail_cc"])).strip()
        )
        bad_list = mb.badEmails(entry)
        cfg_emails = [a for a in mb.vendorEmails(entry) if a not in bad_list]
        extra_cc = mb.extraCc({}, entry, sender_email=cfg.gmail_user)
        all_addrs = sorted(set(cfg_emails + bad_list + extra_cc))
        inferred = {
            a.split("@")[-1]
            for a in all_addrs
            if "@" in a and a.split("@")[-1] not in mb.CONSUMER_AND_SELF_DOMAINS
        }
        v_domains = sorted(
            inferred | set(mb.parseDomains(entry.get("extra_domains", [])))
        )
        eff_cc = mb.mergeCc(
            base_cc, extra_cc, cfg_emails + bad_list, sender_email=cfg.gmail_user
        )
        return {
            "base_cc": base_cc,
            "bad_list": bad_list,
            "cfg_emails": cfg_emails,
            "extra_cc": extra_cc,
            "all_addrs": all_addrs,
            "v_domains": v_domains,
            "eff_cc": eff_cc,
        }

    def _assembleContactRecord(
        self,
        c: dict,
        key: str,
        slug: str,
        raw_name: str,
        primary_cat: str,
        all_roles: List[str],
        nda_signed: bool,
        policy: Dict[str, Any],
        self_test: bool,
        cc_override: Optional[str],
    ) -> dict:
        """Assemble record dictionary and optional MIME payload for contact."""
        cfg = self.config
        mb = MimeBuilder
        omit_ref = bool(c.get("omit_ref_footer", policy["omit_ref_footer"]))
        s_comp = str(c.get("sender_company") or policy["sender_company"] or "").strip()
        org = str(c.get("org") or c.get("organization") or "").strip()
        cat_title = str(c.get("category_title") or policy["category_title"]).strip()
        rt = self._resolveContactRouting(c, policy, cc_override)
        ref_id = cfg.formatRefId(key)
        has_init, subj, plain_b, html_b = self._renderInitialOutreach(
            c, key, raw_name, cat_title, s_comp, omit_ref, ref_id,
            rt["cfg_emails"], rt["eff_cc"], policy, self_test,
        )
        raw_q = str(c.get("thread_query") or "").strip()
        has_targets = bool(rt["cfg_emails"] or rt["extra_cc"] or rt["v_domains"])
        eff_q = raw_q or (
            mb.externalQuery(
                rt["cfg_emails"] + rt["extra_cc"], rt["v_domains"], gmail_label=cfg.gmail_label
            )
            if has_targets
            else ""
        )
        ext_thread = bool(c.get("external_thread", (not has_init) and bool(eff_q)))
        actual_to = [cfg.gmail_user] if (self_test and rt["cfg_emails"]) else rt["cfg_emails"]
        eng = str(c.get("engineering_notes") or c.get("context_notes") or "").strip()
        s_disp = str(c.get("sender_display") or policy["sender_display"] or cfg.sender_display).strip()
        p_to = rt["cfg_emails"][0] if rt["cfg_emails"] else (rt["bad_list"][0] if rt["bad_list"] else "")
        rec = {
            "key": key, "slug": slug, "vendor_slug": slug, "is_contact_shard": True,
            "person_id": str(c.get("person_id") or "").strip(), "organization": org,
            "contact_name": raw_name, "primary_category": primary_cat, "roles": all_roles,
            "mode": str(c.get("mode") or policy["mode"] or "outreach").strip().lower(),
            "omit_ref_footer": omit_ref, "has_initial_outreach": has_init,
            "opsec_tier": policy["opsec_tier"], "nda_signed": nda_signed,
            "draft_prompt_rules": policy["draft_prompt_rules"], "project_slug": cfg.project_slug,
            "emit_legacy_hcip_headers": cfg.emit_legacy_hcip_headers,
            "forbidden_outbound_substrings": policy["forbidden_outbound_substrings"],
            "rfq_ref_id": ref_id, "ref_prefix": cfg.ref_prefix, "ref_label": cfg.ref_label,
            "subject_prefix": cfg.subject_prefix, "sender_email": cfg.gmail_user,
            "sender_display": s_disp, "message_id_domain": cfg.message_id_domain,
            "rfq_id": f"contacts_{primary_cat}", "sender_company": s_comp or cfg.report_title,
            "package_category_title": str(policy["category_title"]).strip(),
            "category_title": cat_title, "subject_vendor": org or raw_name,
            "vendor_name": f"{raw_name} ({org})" if org and org not in raw_name else raw_name,
            "greeting": str(c.get("greeting") or raw_name.split()[0]).strip(),
            "to": ", ".join(actual_to), "configured_emails": actual_to,
            "bad_emails": rt["bad_list"], "extra_cc": [] if self_test else rt["extra_cc"],
            "all_known_emails": rt["all_addrs"], "vendor_domains": rt["v_domains"],
            "external_thread": ext_thread, "thread_query": eff_q,
            "opsec_note": str(c.get("opsec_note") or "").strip(),
            "engineering_notes": eng, "v10_engineering_notes": eng,
            "bom_meta_override": None, "package_baselines": cfg.package_baselines,
            "cc": rt["base_cc"], "effective_cc": rt["eff_cc"] if not self_test else rt["base_cc"],
            "primary_to": p_to, "phones": str(c.get("phones") or c.get("phone") or "—").strip() or "—",
            "subject": subj, "all_package_items": [], "scoped_item_numbers": [],
            "bom_items": [], "vendor_items": [], "plain_body": plain_b, "html_body": html_b,
        }
        rec["msg"] = (
            mb.createMime(rec, actual_to, config=cfg)
            if (has_init and actual_to)
            else EmailMessage(policy=mb.UNFOLDED_SMTP_POLICY)
        )
        return rec

    def buildContacts(
        self,
        contacts_dir: Optional[Path],
        self_test: bool = False,
        cc_override: Optional[str] = None,
        existing_keys: Optional[Sequence[str]] = None,
    ) -> List[dict]:
        """Load per-category contacts/*.json shards into validated records."""
        if contacts_dir is None or not Path(contacts_dir).is_dir():
            return []
        seen_keys: Dict[str, str] = {
            str(k): "rfq_vendors.json" for k in (existing_keys or ())
        }
        records: List[dict] = []
        shard_files = sorted(
            (
                p
                for p in Path(contacts_dir).glob("*.json")
                if p.is_file()
                and not p.name.startswith(".")
                and not p.name.endswith((".bak", ".tmp", ".prev.json"))
            ),
            key=lambda p: p.name,
        )
        for shard_path in shard_files:
            shard_cat, entries = self.parseShard(shard_path)
            norm_cat = self.config.validateCategory(shard_cat)
            for entry in entries:
                records.append(
                    self._buildSingleContact(
                        entry,
                        shard_path,
                        norm_cat,
                        seen_keys,
                        self_test,
                        cc_override,
                    )
                )
        return records
