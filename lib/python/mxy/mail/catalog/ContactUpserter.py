"""Sharded contact upserter, contacts_ledger store, and summary renderer."""

import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # HtmlRenderer

from .PackageCatalog import PackageCatalog


class ContactUpserter:
    """Manages sharded contact upserts, call notes, and CONTACTS_SUMMARY.md."""

    def __init__(
        self,
        paths: core.Paths,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind workspace path resolver and campaign configuration."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.config_path, domain_project=paths.domain_project
        )

    @staticmethod
    def saveJsonAtomic(path: Path, payload: Any) -> None:
        """Write JSON payload atomically via a .tmp sibling file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp.replace(path)

    def _loadAllShards(self) -> Dict[str, List[Dict[str, Any]]]:
        """Load existing contacts/category.json shards keyed by category."""
        shards: Dict[str, List[Dict[str, Any]]] = {}
        for shard_p in self.paths.discoverShards():
            cat, entries = PackageCatalog.parseShard(shard_p)
            norm = core.ProjectConfig.validateCategory(cat)
            shards[norm] = [dict(c) for c in entries]
        return shards

    def _writeShard(
        self, category: str, contacts: List[Dict[str, Any]]
    ) -> Path:
        """Persist contacts/category.json atomically or unlink when empty."""
        shard_path = self.paths.shardPath(category)
        if not contacts:
            if shard_path.exists():
                shard_path.unlink()
            return shard_path
        ordered = sorted(
            contacts,
            key=lambda c: PackageCatalog.normalizeSlug(
                str(c.get("slug") or c.get("name") or "")
            ),
        )
        self.saveJsonAtomic(
            shard_path, {"category": category, "contacts": ordered}
        )
        return shard_path

    @staticmethod
    def _mergePhones(existing_phones: str, new_phones: str) -> str:
        """Merge slash-separated phone strings without duplicates."""
        parts: List[str] = []
        for raw in (existing_phones, new_phones):
            val = str(raw or "").strip()
            if not val or val == "\u2014":
                continue
            for seg in val.split("/"):
                clean = seg.strip()
                if clean and clean != "\u2014" and clean not in parts:
                    parts.append(clean)
        return " / ".join(parts)

    def appendNote(self, contact_key: str, note_text: str) -> Path:
        """Write a timestamped note into vendor_threads/contact_key/calls/."""
        calls_dir = self.paths.vendor_threads_dir / contact_key / "calls"
        calls_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_p = calls_dir / f"log_{stamp}.md"
        seq = 1
        while out_p.exists():
            seq += 1
            out_p = calls_dir / f"log_{stamp}_{seq}.md"
        out_p.write_text(str(note_text).strip() + "\n", encoding="utf-8")
        return out_p

    @staticmethod
    def _findExisting(
        shards: Dict[str, List[Dict[str, Any]]],
        candidate_key: str,
        norm_slug: str,
        clean_pid: str,
        incoming_emails: List[str],
    ) -> Tuple[Optional[str], Optional[int], Dict[str, Any]]:
        """Locate an existing contact entry across all category shards."""
        pkg = PackageCatalog
        inc_set = set(incoming_emails)
        for s_cat, entries in shards.items():
            for idx, entry in enumerate(entries):
                e_slug = pkg.normalizeSlug(
                    str(entry.get("slug") or entry.get("name") or "")
                )
                e_key = pkg.personKey(
                    e_slug, str(entry.get("key_override") or "")
                )
                e_pid = str(entry.get("person_id") or "").strip()
                e_emails = set(pkg.vendorEmails(entry))
                pid_hit = (
                    bool(clean_pid and e_pid)
                    and clean_pid.lower() == e_pid.lower()
                )
                if (
                    e_key == candidate_key
                    or e_slug == norm_slug
                    or pid_hit
                    or (inc_set and bool(e_emails & inc_set))
                ):
                    return s_cat, idx, dict(entry)
        return None, None, {}

    @classmethod
    def _buildCoreRecord(
        cls,
        existing: Dict[str, Any],
        target_cat: str,
        found_cat: Optional[str],
        clean_name: str,
        slug: str,
        key_override: str,
        org: str,
        inc_emails: List[str],
        phones: str,
        inc_roles: List[str],
        clean_pid: str,
    ) -> Tuple[str, Dict[str, Any]]:
        """Merge identity, emails, phones, and roles into contact record."""
        pkg = PackageCatalog
        preserved_slug = pkg.normalizeSlug(
            str(existing.get("slug") or slug or clean_name)
        )
        preserved_over = str(
            key_override or existing.get("key_override") or ""
        ).strip()
        final_key = pkg.personKey(preserved_slug, preserved_over)
        merged_emails = list(
            dict.fromkeys(pkg.vendorEmails(existing) + inc_emails)
        )
        prior_roles = pkg.parseRoles(existing.get("roles", []))
        carry = [found_cat] if (found_cat and found_cat != target_cat) else []
        merged_roles = [
            r
            for r in dict.fromkeys([*prior_roles, *carry, *inc_roles])
            if r != target_cat
        ]
        merged_phones = cls._mergePhones(
            str(existing.get("phones") or ""), phones
        )

        rec: Dict[str, Any] = dict(existing)
        rec["slug"] = preserved_slug
        if preserved_over:
            rec["key_override"] = preserved_over
        rec["primary_category"] = target_cat
        rec["name"] = clean_name or str(existing.get("name") or "")
        if org.strip() or existing.get("org"):
            rec["org"] = org.strip() or str(existing.get("org") or "")
        rec["emails"] = merged_emails
        rec.pop("email", None)
        rec.pop("to_emails", None)
        if merged_phones:
            rec["phones"] = merged_phones
        rec["roles"] = merged_roles
        if clean_pid or existing.get("person_id"):
            rec["person_id"] = clean_pid or str(
                existing.get("person_id") or ""
            )
        return final_key, rec

    @classmethod
    def _applyOptionalFields(
        cls,
        rec: Dict[str, Any],
        existing: Dict[str, Any],
        opts: Dict[str, Any],
    ) -> None:
        """Apply optional contact metadata, emails, domains, and OPSEC flags."""
        pkg = PackageCatalog
        opt_keys = (
            "opsec_note",
            "initial_subject",
            "thread_query",
            "sender_company",
            "greeting",
        )
        for key in opt_keys:
            val = str(opts.get(key) or "").strip()
            if val:
                rec[key] = val
        if opts.get("opsec_tier") is not None:
            rec["opsec_tier"] = int(opts["opsec_tier"])
        if opts.get("nda_signed") is not None:
            rec["nda_signed"] = bool(opts["nda_signed"])
        init_md = str(opts.get("initial_markdown") or "").strip()
        if init_md:
            rec["initial_markdown"] = init_md
            rec.pop("initial_body", None)
        if opts.get("extra_cc"):
            prior_cc = pkg.parseEmails(existing.get("extra_cc"))
            inc_cc = pkg.parseEmails(opts["extra_cc"])
            rec["extra_cc"] = list(dict.fromkeys(prior_cc + inc_cc))
        if opts.get("extra_domains"):
            prior_dom = pkg.parseDomains(existing.get("extra_domains"))
            inc_dom = pkg.parseDomains(opts["extra_domains"])
            rec["extra_domains"] = list(dict.fromkeys(prior_dom + inc_dom))

    def _persistShardMutation(
        self,
        shards: Dict[str, List[Dict[str, Any]]],
        target_cat: str,
        found_cat: Optional[str],
        found_idx: Optional[int],
        record_dict: Dict[str, Any],
    ) -> Tuple[str, Optional[str], Path]:
        """Update, move, or append contact entry across category shards."""
        moved_from: Optional[str] = None
        if found_cat is not None and found_idx is not None:
            if found_cat == target_cat:
                shards[target_cat][found_idx] = record_dict
                action = "updated"
            else:
                moved_from = found_cat
                shards[found_cat].pop(found_idx)
                self._writeShard(found_cat, shards[found_cat])
                shards.setdefault(target_cat, []).append(record_dict)
                action = "moved"
        else:
            shards.setdefault(target_cat, []).append(record_dict)
            action = "created"
        shard_path = self._writeShard(target_cat, shards[target_cat])
        return action, moved_from, shard_path

    def upsertContact(
        self,
        category: str,
        name: str,
        org: str = "",
        emails: Any = None,
        phones: str = "",
        roles: Any = None,
        person_id: str = "",
        opsec_note: str = "",
        opsec_tier: Optional[int] = None,
        nda_signed: Optional[bool] = None,
        note: str = "",
        initial_subject: str = "",
        initial_markdown: str = "",
        thread_query: str = "",
        extra_cc: Any = None,
        extra_domains: Any = None,
        sender_company: str = "",
        greeting: str = "",
        slug: str = "",
        key_override: str = "",
    ) -> Dict[str, Any]:
        """Insert or update a contact across shards preserving person__slug."""
        pkg = PackageCatalog
        target_cat = core.ProjectConfig.validateCategory(category)
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Contact name cannot be empty.")

        norm_slug = pkg.normalizeSlug(slug or clean_name)
        cand_key = pkg.personKey(norm_slug, key_override)
        inc_emails = pkg.parseEmails(emails)
        inc_roles = [
            core.ProjectConfig.validateCategory(r)
            for r in pkg.parseRoles(roles)
        ]
        clean_pid = str(person_id or "").strip()

        shards = self._loadAllShards()
        found_cat, found_idx, existing = self._findExisting(
            shards, cand_key, norm_slug, clean_pid, inc_emails
        )
        final_key, rec = self._buildCoreRecord(
            existing,
            target_cat,
            found_cat,
            clean_name,
            slug,
            key_override,
            org,
            inc_emails,
            phones,
            inc_roles,
            clean_pid,
        )
        self._applyOptionalFields(
            rec,
            existing,
            {
                "opsec_note": opsec_note,
                "opsec_tier": opsec_tier,
                "nda_signed": nda_signed,
                "initial_subject": initial_subject,
                "initial_markdown": initial_markdown,
                "thread_query": thread_query,
                "extra_cc": extra_cc,
                "extra_domains": extra_domains,
                "sender_company": sender_company,
                "greeting": greeting,
            },
        )
        action, moved_from, shard_path = self._persistShardMutation(
            shards, target_cat, found_cat, found_idx, rec
        )
        note_path = (
            self.appendNote(final_key, note)
            if str(note or "").strip()
            else None
        )
        return {
            "action": action,
            "key": final_key,
            "primary_category": target_cat,
            "moved_from": moved_from,
            "shard_path": shard_path,
            "note_path": note_path,
            "contact": rec,
        }

    def applyUpserts(
        self, raw_contacts: Sequence[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Batch-apply contacts_to_upsert entries from a Mode B payload."""
        results: List[Dict[str, Any]] = []
        for idx, item in enumerate(raw_contacts or (), 1):
            if not isinstance(item, dict):
                raise ValueError(
                    f"contacts_to_upsert[{idx}] must be an object."
                )
            raw_cat = str(
                item.get("primary_category") or item.get("category") or ""
            ).strip()
            if not raw_cat:
                raise ValueError(
                    f"contacts_to_upsert[{idx}] is missing "
                    "'category' / 'primary_category'."
                )
            raw_name = str(item.get("name") or "").strip()
            if not raw_name:
                raise ValueError(
                    f"contacts_to_upsert[{idx}] is missing 'name'."
                )
            raw_tier = item.get("opsec_tier")
            tier_int = (
                int(raw_tier)
                if isinstance(raw_tier, int) and not isinstance(raw_tier, bool)
                else None
            )
            emails_val = (
                item.get("emails") or item.get("email") or item.get("to_emails")
            )
            init_md = str(
                item.get("initial_markdown") or item.get("initial_body") or ""
            )
            results.append(
                self.upsertContact(
                    category=raw_cat,
                    name=raw_name,
                    org=str(item.get("org") or item.get("organization") or ""),
                    emails=emails_val,
                    phones=str(item.get("phones") or item.get("phone") or ""),
                    roles=item.get("roles"),
                    person_id=str(item.get("person_id") or ""),
                    opsec_note=str(item.get("opsec_note") or ""),
                    opsec_tier=tier_int,
                    nda_signed=(
                        bool(item["nda_signed"])
                        if "nda_signed" in item
                        else None
                    ),
                    note=str(item.get("note") or ""),
                    initial_subject=str(item.get("initial_subject") or ""),
                    initial_markdown=init_md,
                    thread_query=str(item.get("thread_query") or ""),
                    extra_cc=item.get("extra_cc"),
                    extra_domains=item.get("extra_domains"),
                    sender_company=str(item.get("sender_company") or ""),
                    greeting=str(item.get("greeting") or ""),
                    slug=str(item.get("slug") or ""),
                    key_override=str(item.get("key_override") or ""),
                )
            )
        return results

    def loadLedger(self) -> Dict[str, Any]:
        """Load contacts_ledger.json from project/data/mail/."""
        p = self.paths.contacts_ledger_path
        if p.is_file():
            try:
                loaded = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    loaded.setdefault("entries", {})
                    loaded.setdefault("last_updated", None)
                    return loaded
            except (OSError, json.JSONDecodeError):
                pass
        return {"entries": {}, "last_updated": None}

    @staticmethod
    def mergeFacts(
        ledger: Dict[str, Any], facts_extracted: Sequence[Dict[str, Any]]
    ) -> int:
        """Merge facts_extracted entries from Mode B into contacts_ledger."""
        entries = ledger.setdefault("entries", {})
        updated = 0
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        for idx, item in enumerate(facts_extracted or (), 1):
            if not isinstance(item, dict):
                raise ValueError(f"facts_extracted[{idx}] must be an object.")
            key = str(item.get("rfq_key") or item.get("key") or "").strip()
            if not key:
                raise ValueError(
                    f"facts_extracted[{idx}] is missing 'rfq_key'."
                )
            slot = entries.setdefault(
                key,
                {
                    "rfq_key": key,
                    "person_id": "",
                    "facts": [],
                    "next_steps": "",
                    "updated_at": now_str,
                },
            )
            if item.get("person_id"):
                slot["person_id"] = str(item["person_id"]).strip()

            raw_facts = item.get("facts")
            if isinstance(raw_facts, list):
                inc_facts = [
                    str(f).strip() for f in raw_facts if str(f).strip()
                ]
            elif isinstance(raw_facts, str) and raw_facts.strip():
                inc_facts = [raw_facts.strip()]
            elif item.get("summary"):
                inc_facts = [str(item["summary"]).strip()]
            else:
                inc_facts = []

            existing_facts: List[str] = list(slot.get("facts") or [])
            for fact in inc_facts:
                if fact not in existing_facts:
                    existing_facts.append(fact)
            slot["facts"] = existing_facts

            if "next_steps" in item and item.get("next_steps") is not None:
                slot["next_steps"] = str(item.get("next_steps") or "").strip()
            slot["updated_at"] = now_str
            updated += 1
        return updated

    def saveLedger(
        self,
        ledger: Dict[str, Any],
        all_records: Sequence[dict],
        state: Optional[dict] = None,
    ) -> Path:
        """Persist contacts_ledger.json and render CONTACTS_SUMMARY.md."""
        ledger["last_updated"] = datetime.datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        self.saveJsonAtomic(self.paths.contacts_ledger_path, ledger)
        return self.writeSummary(all_records, ledger=ledger, state=state)

    @staticmethod
    def _formatSummaryRow(
        rec: dict,
        led: Dict[str, Any],
        threads: Dict[str, Any],
        drafted: Dict[str, Any],
    ) -> Tuple[str, List[str]]:
        """Render one CONTACTS_SUMMARY.md table row and optional dossier."""
        esc = message.HtmlRenderer.escapeMdCell
        tk = "\x60"
        key = rec["key"]
        pid = str(led.get("person_id") or rec.get("person_id") or "").strip()
        pid_prefix = f"{pid} \u2014 " if pid else ""
        label = f"**{esc(pid_prefix + rec['vendor_name'])}** ({tk}{key}{tk})"

        prim = str(rec.get("primary_category") or "advisor")
        extra_hats = [h for h in (rec.get("roles") or []) if h != prim]
        hats = prim if not extra_hats else f"{prim} (+{', '.join(extra_hats)})"
        nda_lbl = "NDA" if rec.get("nda_signed") else "Pre-NDA"
        opsec = f"T{rec.get('opsec_tier', 2)} ({nda_lbl})"

        t_st = threads.get(key) or {}
        raw_status = str(t_st.get("status") or "NOT_SENT")
        if raw_status == "NOT_SENT" and key in drafted:
            raw_status = "DRAFT_STAGED"
        next_step = esc(led.get("next_steps") or "\u2014")
        row = (
            f"| {label} | {esc(hats)} | {esc(opsec)} | "
            f"**{esc(raw_status)}** | {next_step} |"
        )

        facts = [
            str(f).strip() for f in (led.get("facts") or []) if str(f).strip()
        ]
        dossier: List[str] = []
        if facts or led.get("next_steps") or rec.get("opsec_note"):
            to_lbl = rec.get("to") or "None"
            ph_lbl = rec.get("phones") or "\u2014"
            dossier.append(
                f"## {pid_prefix}{rec['vendor_name']} ({tk}{key}{tk})"
            )
            dossier.append(
                f"* **Category & Roles:** {tk}{hats}{tk} | "
                f"**Emails:** {tk}{to_lbl}{tk} | **Phone:** {ph_lbl}"
            )
            if rec.get("opsec_note"):
                dossier.append(f"* **OPSEC Note:** {rec['opsec_note']}")
            for fact in facts:
                dossier.append(f"* **Fact:** {fact}")
            if led.get("next_steps"):
                dossier.append(f"* **Next Steps:** {led['next_steps']}")
            dossier.append("")
        return row, dossier

    def writeSummary(
        self,
        all_records: Sequence[dict],
        ledger: Optional[Dict[str, Any]] = None,
        state: Optional[dict] = None,
    ) -> Path:
        """Render CONTACTS_SUMMARY.md across non-BOM outreach contacts."""
        active_ledger = ledger if ledger is not None else self.loadLedger()
        entries: Dict[str, Any] = active_ledger.get("entries") or {}
        threads: Dict[str, Any] = (state or {}).get("threads") or {}
        drafted: Dict[str, Any] = (state or {}).get("drafted") or {}
        outreach = [
            r
            for r in all_records
            if bool(r.get("is_contact_shard"))
            or str(r.get("mode") or "").lower() == "outreach"
        ]
        stamp = active_ledger.get(
            "last_updated"
        ) or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        title = self.config.report_title
        lines: List[str] = [
            f"# {title} Multi-Category Stakeholder & Outreach Summary",
            f"* **Last Updated:** {stamp}",
            f"* **Tracked Outreach Contacts:** {len(outreach)}\n",
            "| Contact & Key | Category & Hats | OPSEC | Status | Next Steps |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        dossiers: List[str] = []
        for rec in outreach:
            row, block = self._formatSummaryRow(
                rec, entries.get(rec["key"]) or {}, threads, drafted
            )
            lines.append(row)
            dossiers.extend(block)

        if dossiers:
            lines.extend(["", "## Extracted Contact Facts & Dossier Notes", ""])
            lines.extend(dossiers)

        out_path = self.paths.contacts_summary_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            "\n".join(lines).rstrip() + "\n", encoding="utf-8"
        )
        return out_path

    # Backward-compatible snake_case aliases for CLI and monolith callers.
    save_json_atomic = saveJsonAtomic
    _load_all_shards = _loadAllShards
    _write_shard = _writeShard
    _merge_phone_strings = _mergePhones
    append_contact_note = appendNote
    upsert_contact = upsertContact
    apply_contacts_to_upsert = applyUpserts
    load_contacts_ledger = loadLedger
    merge_facts_into_ledger = mergeFacts
    save_contacts_ledger = saveLedger
    write_contacts_summary = writeSummary
