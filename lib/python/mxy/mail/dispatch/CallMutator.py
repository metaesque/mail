"""Atomic vendor/contact email shard mutator and audiox recording stager."""

import datetime
import json
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig


class CallMutator:
    """Updates estimator emails across JSON shards and stages audiox calls."""

    ALLOWED_AUDIO_EXTENSIONS = {
        ".m4a",
        ".mp3",
        ".wav",
        ".aac",
        ".ogg",
        ".flac",
        ".webm",
        ".mp4",
    }

    def __init__(
        self, paths: core.Paths, config: Optional[core.ProjectConfig] = None
    ) -> None:
        """Bind workspace paths and campaign configuration."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )

    @staticmethod
    def saveJsonPretty(path: Path, payload: Any) -> None:
        """Write JSON atomically via a .tmp sibling preserving key order."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp.replace(path)

    def opsecBanner(self, record: dict) -> str:
        """Return concise pre-call OPSEC and entity-isolation reminder."""
        sender_co = str(
            record.get("sender_company") or self.config.report_title
        ).strip()
        opsec_note = str(record.get("opsec_note") or "").strip()
        forbid = [
            str(x)
            for x in (record.get("forbidden_outbound_substrings") or [])
            if str(x)
        ]
        low_co = sender_co.lower()
        if opsec_note:
            base = opsec_note
        elif "compute" in low_co:
            base = (
                f"Identify strictly as {sender_co}. "
                "NEVER mention the Hamlet of Hays, the agricultural affiliate, "
                "or the greenhouse."
            )
        elif "ag-energy" in low_co or "ag energy" in low_co:
            base = (
                f"Identify strictly as {sender_co}. "
                "NEVER mention compute, AI, GPUs, data centers, or "
                "the compute affiliate."
            )
        else:
            base = (
                f"Identify as {sender_co}; share only the minimum scope "
                "facts needed for this counterparty."
            )
        if forbid:
            return f"{base} [Forbidden terms: {', '.join(forbid)}]"
        return base

    @staticmethod
    def _applyEmailDiff(
        entry: dict, to_add: List[str], to_bad: List[str]
    ) -> Tuple[List[str], List[str], List[str], List[str]]:
        """Apply add and mark-bad email lists onto a vendor or contact entry."""
        pkg = catalog.PackageCatalog
        cur_emails = pkg.vendorEmails(entry)
        cur_bads = list(entry.get("bad_emails") or [])
        cur_bad_addrs = set(pkg.badEmails(entry))
        added_actual: List[str] = []
        marked_bad_actual: List[str] = []

        for b_addr in to_bad:
            if b_addr in cur_emails:
                cur_emails.remove(b_addr)
            if b_addr not in cur_bad_addrs:
                cur_bads.append(f"{b_addr} (Marked invalid via CLI)")
                cur_bad_addrs.add(b_addr)
                marked_bad_actual.append(b_addr)

        for a_addr in to_add:
            if a_addr in cur_bad_addrs:
                cur_bads = [
                    raw_b
                    for raw_b in cur_bads
                    if a_addr not in pkg.parseEmails(raw_b)
                ]
                cur_bad_addrs.discard(a_addr)
            if a_addr not in cur_emails:
                cur_emails.append(a_addr)
                added_actual.append(a_addr)
        return cur_emails, cur_bads, added_actual, marked_bad_actual

    def _updateShardEmails(
        self, record: dict, to_add: List[str], to_bad: List[str]
    ) -> Dict[str, Any]:
        """Mutate active and bad email lists inside contacts/category.json."""
        pkg = catalog.PackageCatalog
        prim_cat = str(record.get("primary_category") or "advisor")
        shard_p = self.paths.shardPath(prim_cat)
        if not shard_p.is_file():
            raise FileNotFoundError(f"Contact shard file not found: {shard_p}")
        declared_cat, entries = pkg.parseShard(shard_p)
        matched = None
        for entry in entries:
            c_slug = pkg.normalizeSlug(
                str(
                    entry.get("slug")
                    or entry.get("vendor_slug")
                    or entry.get("name")
                    or ""
                )
            )
            c_key = pkg.personKey(c_slug, str(entry.get("key_override") or ""))
            if c_key == record["key"] or c_slug == record.get("slug"):
                matched = entry
                break
        if matched is None:
            raise ValueError(
                f"Contact '{record['key']}' not found inside {shard_p}."
            )

        cur_emails, cur_bads, added, marked = self._applyEmailDiff(
            matched, to_add, to_bad
        )
        matched["emails"] = cur_emails
        matched.pop("email", None)
        matched.pop("to_emails", None)
        matched["bad_emails"] = cur_bads
        self.saveJsonPretty(
            shard_p, {"category": declared_cat, "contacts": entries}
        )
        return {
            "added": added,
            "marked_bad": marked,
            "updated_path": shard_p,
            "active_emails": cur_emails,
        }

    def _updateVendorJsonEmails(
        self, record: dict, to_add: List[str], to_bad: List[str]
    ) -> Dict[str, Any]:
        """Mutate active and bad email lists inside rfq_vendors.json."""
        vendors_p = self.paths.vendorsJsonPath
        if not vendors_p.is_file():
            raise FileNotFoundError(f"Vendors JSON file not found: {vendors_p}")
        categories = json.loads(vendors_p.read_text(encoding="utf-8"))
        target = None
        for cat in categories:
            if str(cat.get("rfq_id")) != str(record.get("rfq_id")):
                continue
            for vendor in cat.get("vendors") or []:
                cand_key = f"{cat['rfq_id']}__{vendor.get('vendor_slug')}"
                if cand_key == record["key"] or vendor.get(
                    "vendor_slug"
                ) == record.get("vendor_slug"):
                    target = vendor
                    break
            if target is not None:
                break
        if target is None:
            raise ValueError(
                f"Vendor '{record['key']}' not found in {vendors_p}."
            )

        cur_emails, cur_bads, added, marked = self._applyEmailDiff(
            target, to_add, to_bad
        )
        if "emails" in target and isinstance(target["emails"], list):
            target["emails"] = cur_emails
        else:
            target["to_emails"] = ", ".join(cur_emails)
        target["bad_emails"] = cur_bads
        self.saveJsonPretty(vendors_p, categories)
        return {
            "added": added,
            "marked_bad": marked,
            "updated_path": vendors_p,
            "active_emails": cur_emails,
        }

    def updateEmails(
        self, record: dict, add_emails: Any = None, mark_bad_emails: Any = None
    ) -> Dict[str, Any]:
        """Atomically add active emails or mark bad emails in vendor/shard."""
        pkg = catalog.PackageCatalog
        to_add = pkg.parseEmails(add_emails)
        to_bad = pkg.parseEmails(mark_bad_emails)
        if not to_add and not to_bad:
            return {
                "added": [],
                "marked_bad": [],
                "updated_path": None,
                "active_emails": list(record.get("configured_emails") or []),
            }
        if bool(record.get("is_contact_shard")):
            return self._updateShardEmails(record, to_add, to_bad)
        return self._updateVendorJsonEmails(record, to_add, to_bad)

    def _buildContextLines(
        self, record: dict, day: datetime.date, notes: str
    ) -> List[str]:
        """Format sidecar context.md lines for a staged audiox call folder."""
        tk = "\x60"
        cat_title = record.get("category_title", "")
        sender_co = record.get("sender_company", self.config.report_title)
        lines: List[str] = [
            f"# RFQ Phone Call Context: {record['vendor_name']}",
            f"* **Date:** {day.isoformat()}",
            f"* **RFQ Thread Key:** {tk}{record['key']}{tk}",
            f"* **Package / Category:** {tk}{record['rfq_id']}{tk} — {cat_title}",
            f"* **Caller Entity:** {sender_co} (Wade Holst)",
            f"* **Counterparty Phones:** {record.get('phones', '—')}",
            f"* **Active Counterparty Emails:** {record.get('to') or 'None'}",
            f"* **OPSEC / Firewall Rule:** {self.opsecBanner(record)}",
        ]
        scoped_items = record.get("vendor_items") or []
        if scoped_items:
            lines.append("\n## Scoped RFQ Items Discussed")
            lines.extend(f"* {item_line}" for item_line in scoped_items)
        if str(notes or "").strip():
            lines.extend(
                ["\n## Immediate Post-Call Notes", str(notes).strip()]
            )
        return lines

    def _writeAudioCallLog(
        self,
        record_key: str,
        meeting_dir: Path,
        audio_dest: Path,
        notes: str,
    ) -> Path:
        """Write pointer log entry inside vendor_threads/<key>/calls/."""
        calls_dir = self.paths.vendorThreadsDir / record_key / "calls"
        calls_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        call_log_path = calls_dir / f"log_{stamp}.md"
        log_seq = 1
        while call_log_path.exists():
            log_seq += 1
            call_log_path = calls_dir / f"log_{stamp}_{log_seq}.md"

        tk = "\x60"
        rel_meeting = self.paths.formatRel(meeting_dir)
        rel_audio = self.paths.formatRel(audio_dest)
        ptr = [
            f"Phone call recording staged for audiox processing: "
            f"{tk}{rel_audio}{tk}",
            f"Audiox Meeting Folder: {tk}{rel_meeting}{tk} "
            f"(sidecar {tk}context.md{tk} written).",
        ]
        if str(notes or "").strip():
            ptr.append(f"Call Notes: {str(notes).strip()}")
        call_log_path.write_text("\n".join(ptr) + "\n", encoding="utf-8")
        return call_log_path

    def ingestAudio(
        self,
        record: dict,
        audio_file: Path,
        notes: str = "",
        call_date: Optional[datetime.date] = None,
    ) -> Dict[str, Path]:
        """Stage call recording and context.md into data/audiox/meetings/."""
        src = Path(audio_file).expanduser().resolve()
        if not src.is_file() or src.stat().st_size == 0:
            raise FileNotFoundError(
                f"Call audio recording not found or empty: {audio_file}"
            )
        ext = src.suffix.lower() or ".m4a"
        if ext not in self.ALLOWED_AUDIO_EXTENSIONS:
            raise ValueError(
                f"Unsupported audio extension {ext!r} for {src.name}; "
                f"expected one of {sorted(self.ALLOWED_AUDIO_EXTENSIONS)}."
            )

        day = call_date or datetime.date.today()
        raw_slug = str(
            record.get("vendor_slug") or record.get("slug") or record["key"]
        )
        kebab = (
            re.sub(r"[^a-z0-9]+", "-", raw_slug.lower()).strip("-") or "call"
        )
        meetings_root = (
            self.paths.projects_root
            / self.paths.domain_project
            / "data"
/ "audio"
            / "meetings"
        )
        meetings_root.mkdir(parents=True, exist_ok=True)

        base_name = f"{day.strftime('%Y%m%d')}-rfq-{kebab}"
        meeting_dir = meetings_root / base_name
        seq = 1
        while meeting_dir.exists() and any(meeting_dir.glob("original.*")):
            seq += 1
            meeting_dir = meetings_root / f"{base_name}-{seq}"
        meeting_dir.mkdir(parents=True, exist_ok=True)

        audio_dest = meeting_dir / f"original{ext}"
        shutil.copy2(src, audio_dest)
        context_path = meeting_dir / "context.md"
        ctx_text = "\n".join(
            self._buildContextLines(record, day, notes)
        ).rstrip()
        context_path.write_text(ctx_text + "\n", encoding="utf-8")
        call_log_path = self._writeAudioCallLog(
            record["key"], meeting_dir, audio_dest, notes
        )
        return {
            "meeting_dir": meeting_dir,
            "audio_dest": audio_dest,
            "context_path": context_path,
            "call_log_path": call_log_path,
        }
