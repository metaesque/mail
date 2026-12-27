"""Unified multi-channel contact directory with collision and OPSEC guards."""

import json
from pathlib import Path
import re
import types as catalog
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import core  # Paths, ProjectConfig

from .ContactUpserter import ContactUpserter
from .PackageCatalog import PackageCatalog

_CAT = catalog


def _commonCls(pkg: Any, name: str) -> Any:
    """Resolve a mxy.core subpackage export whether module or class."""
    obj = getattr(pkg, name)
    return getattr(obj, name, obj)


class ContactDir:
    """Bridges contact shards, ledger facts, and multi-channel handles."""

    CHANNELS: Tuple[str, ...] = (
        "email",
        "sms",
        "whatsapp",
        "signal",
        "telegram",
        "discord",
    )
    CHANNEL_ALIASES: Dict[str, str] = {
        "mail": "email",
        "phone": "sms",
        "text": "sms",
        "wa": "whatsapp",
        "tg": "telegram",
    }
    PHONE_CHANNELS = frozenset({"sms", "whatsapp", "signal"})
    HANDLES_REL_PATH = "metacomm/channel_handles.json"

    def __init__(
        self,
        paths: core.Paths,
        config: Optional[core.ProjectConfig] = None,
        catalog: Optional[PackageCatalog] = None,
        upsert_mgr: Optional[ContactUpserter] = None,
    ) -> None:
        """Bind workspace paths, config, package catalog, and upserter."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self.catalog = catalog or PackageCatalog(config=self.config)
        self.upsert_mgr = upsert_mgr or ContactUpserter(
            paths, config=self.config
        )

    @property
    def handlesPath(self) -> Path:
        """Return project/data/mail/metacomm/channel_handles.json path."""
        return self.paths.domain_rfq_dir / self.HANDLES_REL_PATH

    @classmethod
    def normalizeChannel(cls, raw_channel: str) -> str:
        """Normalize and validate a channel identifier against CHANNELS."""
        clean = str(raw_channel or "").strip().lower().replace("-", "_")
        resolved = cls.CHANNEL_ALIASES.get(clean, clean)
        if resolved not in cls.CHANNELS:
            allowed = ", ".join(cls.CHANNELS)
            raise ValueError(
                f"Unsupported channel {raw_channel!r}; "
                f"expected one of: {allowed}"
            )
        return resolved

    @staticmethod
    def _normalizePhoneHandle(
        chan: str, token: str, raw_handle: str
    ) -> str:
        """Normalize an SMS, WhatsApp, or Signal phone handle to E.164."""
        stripped = re.sub(
            r"^(?:whatsapp:|signal:|sms:|tel:)", "", token, flags=re.I
        ).strip()
        has_plus = stripped.startswith("+")
        digits = re.sub(r"\D+", "", stripped)
        if len(digits) == 10 and not has_plus:
            return f"+1{digits}"
        if 11 <= len(digits) <= 15:
            return f"+{digits}"
        if has_plus and 8 <= len(digits) <= 15:
            return f"+{digits}"
        raise ValueError(
            f"Invalid E.164/NANP phone handle for {chan}: {raw_handle!r}"
        )

    @classmethod
    def normalizeHandle(cls, channel: str, raw_handle: str) -> str:
        """Normalize a channel handle into canonical form or raise error."""
        chan = cls.normalizeChannel(raw_channel=channel)
        token = str(raw_handle or "").strip()
        if not token:
            raise ValueError(f"Empty handle for channel {chan!r}.")

        if chan == "email":
            lowered = token.lower()
            if "@" not in lowered or " " in lowered:
                raise ValueError(f"Invalid email handle: {raw_handle!r}")
            return lowered

        if chan in cls.PHONE_CHANNELS:
            return cls._normalizePhoneHandle(chan, token, raw_handle)

        if chan == "telegram":
            if re.fullmatch(r"-?\d{5,20}", token):
                return token
            uname = token.lstrip("@").strip().lower()
            if not re.fullmatch(r"[a-z0-9_]{3,64}", uname):
                raise ValueError(f"Invalid Telegram handle: {raw_handle!r}")
            return f"@{uname}"

        snowflake = token.strip()
        if re.fullmatch(r"\d{15,22}", snowflake):
            return snowflake
        d_name = snowflake.lstrip("@").lower()
        if not re.fullmatch(r"[a-z0-9_.#]{2,64}", d_name):
            raise ValueError(f"Invalid Discord handle: {raw_handle!r}")
        return d_name

    @classmethod
    def _extractPhones(cls, raw_phones: Any) -> List[str]:
        """Extract deduplicated E.164 phone numbers from raw phone text."""
        if isinstance(raw_phones, (list, tuple, set)):
            segments = [str(x) for x in raw_phones]
        else:
            segments = re.split(r"[/,;]+", str(raw_phones or ""))
        normalized: List[str] = []
        for seg in segments:
            cand = seg.strip()
            if not cand:
                continue
            try:
                e164 = cls.normalizeHandle("sms", cand)
            except ValueError:
                continue
            if e164 not in normalized:
                normalized.append(e164)
        return normalized

    @classmethod
    def _normalizeHandleList(cls, channel: str, raw_vals: Any) -> List[str]:
        """Normalize a string or iterable of handles for channel."""
        if raw_vals is None:
            return []
        items = (
            list(raw_vals)
            if isinstance(raw_vals, (list, tuple, set))
            else [x for x in re.split(r"[,;\s]+", str(raw_vals)) if x]
        )
        out: List[str] = []
        for item in items:
            norm = cls.normalizeHandle(channel, str(item))
            if norm not in out:
                out.append(norm)
        return out

    def loadOverlay(self) -> Dict[str, Dict[str, Any]]:
        """Load per-contact handle overrides from channel_handles.json."""
        p = self.handlesPath
        if not p.is_file():
            return {}
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        contacts = raw.get("contacts", raw)
        if not isinstance(contacts, dict):
            return {}
        return {
            str(k): dict(v)
            for k, v in contacts.items()
            if isinstance(v, dict) and str(k).strip()
        }

    def _loadRecords(
        self, include_vendors: bool = True, include_contacts: bool = True
    ) -> List[dict]:
        """Load source vendor and/or sharded outreach records."""
        has_vendors = (
            include_vendors
            and self.paths.vendorsJsonPath.is_file()
            and self.paths.templatePath.is_file()
        )
        if has_vendors:
            return self.catalog.buildMessages(
                template_path=self.paths.templatePath,
                json_path=self.paths.vendorsJsonPath,
                include_contacts=include_contacts,
                contacts_dir=self.paths.contactsDir,
            )
        if include_contacts:
            return self.catalog.buildContacts(self.paths.contactsDir)
        return []

    def _collectHandles(
        self, base: Mapping[str, Any], overlay: Mapping[str, Any]
    ) -> Tuple[Dict[str, List[str]], str]:
        """Merge base email/phone handles with overlay handles and pref."""
        handles: Dict[str, List[str]] = {c: [] for c in self.CHANNELS}
        for em in base.get("configured_emails") or ():
            norm_em = self.normalizeHandle("email", str(em))
            if norm_em not in handles["email"]:
                handles["email"].append(norm_em)
        for ph in self._extractPhones(base.get("phones")):
            if ph not in handles["sms"]:
                handles["sms"].append(ph)

        ov_handles = overlay.get("handles")
        ov_dict = ov_handles if isinstance(ov_handles, Mapping) else overlay
        for chan in self.CHANNELS:
            if chan in ov_dict:
                for val in self._normalizeHandleList(chan, ov_dict.get(chan)):
                    if val not in handles[chan]:
                        handles[chan].append(val)

        raw_pref = str(
            overlay.get("preferred_channel")
            or base.get("preferred_channel")
            or ""
        ).strip()
        if raw_pref:
            pref_chan = self.normalizeChannel(raw_pref)
        else:
            pref_chan = next((c for c in self.CHANNELS if handles[c]), "email")
        return handles, pref_chan

    def _resolveEntryPolicy(
        self, base: Mapping[str, Any], overlay: Mapping[str, Any]
    ) -> Tuple[str, List[str], bool, Dict[str, Any]]:
        """Resolve normalized category, roles, NDA flag, and OPSEC policy."""
        primary_cat = self.config.normalizeCategory(
            str(
                overlay.get("primary_category")
                or base.get("primary_category")
                or "advisor"
            )
        )
        raw_roles = list(base.get("roles") or []) + list(
            overlay.get("roles") or []
        )
        roles = [
            self.config.normalizeCategory(r)
            for r in raw_roles
            if self.config.normalizeCategory(r)
        ]
        roles_dedup = list(dict.fromkeys([primary_cat, *roles]))
        nda = bool(overlay.get("nda_signed", base.get("nda_signed", False)))
        raw_tier = overlay.get("opsec_tier", base.get("opsec_tier"))
        tier_int = (
            int(raw_tier)
            if isinstance(raw_tier, int) and not isinstance(raw_tier, bool)
            else None
        )
        policy = self.config.resolvePolicy(
            primary_category=primary_cat,
            roles=roles_dedup,
            nda_signed=nda,
            explicit_opsec_tier=tier_int,
            extra_forbidden=tuple(overlay.get("extra_forbidden") or ()),
        )
        return primary_cat, roles_dedup, nda, policy

    def _buildEntry(
        self,
        rec: Optional[Mapping[str, Any]],
        key: str,
        overlay: Mapping[str, Any],
        ledger_slot: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Compile one unified contact entry with strictest-union OPSEC."""
        base = dict(rec or {})
        primary_cat, roles_dedup, nda, policy = self._resolveEntryPolicy(
            base, overlay
        )
        handles, pref_chan = self._collectHandles(base, overlay)
        hooks = [
            str(x).strip()
            for x in (overlay.get("dossier_files") or ())
            if str(x).strip()
        ]
        def_prof = (
            "vendor_rfq"
            if str(base.get("mode") or "") == "rfq"
            else "investor_outreach"
        )
        prof_id = str(overlay.get("campaign_profile") or def_prof).strip()
        name_val = (
            overlay.get("name")
            or base.get("contact_name")
            or base.get("vendor_name")
            or key
        )
        pid_val = (
            ledger_slot.get("person_id")
            or overlay.get("person_id")
            or base.get("person_id")
            or ""
        )
        return {
            "key": key,
            "name": str(name_val).strip(),
            "organization": str(
                overlay.get("organization") or base.get("organization") or ""
            ).strip(),
            "person_id": str(pid_val).strip(),
            "primary_category": primary_cat,
            "roles": roles_dedup,
            "nda_signed": nda,
            "opsec_tier": int(policy["opsec_tier"]),
            "forbidden_outbound_substrings": list(
                policy["forbidden_outbound_substrings"]
            ),
            "draft_prompt_rules": list(policy["draft_prompt_rules"]),
            "sender_display": str(policy["sender_display"]),
            "sender_company": str(
                base.get("sender_company") or policy["sender_company"] or ""
            ),
            "handles": handles,
            "preferred_channel": pref_chan,
            "campaign_profile": prof_id,
            "dossier_files": hooks,
            "facts": list(ledger_slot.get("facts") or []),
            "next_steps": str(ledger_slot.get("next_steps") or "").strip(),
        }

    @classmethod
    def _verifyNoCollisions(
        cls, directory: Mapping[str, Dict[str, Any]]
    ) -> Dict[Tuple[str, str], str]:
        """Ensure every (channel, handle) pair resolves to one contact."""
        index: Dict[Tuple[str, str], str] = {}
        for key, entry in directory.items():
            handles = entry.get("handles") or {}
            for chan in cls.CHANNELS:
                for h_val in handles.get(chan) or ():
                    pair = (chan, h_val)
                    prior = index.get(pair)
                    if prior is not None and prior != key:
                        raise ValueError(
                            f"Ambiguous {chan} handle collision on {h_val!r} "
                            f"between {prior!r} and {key!r}."
                        )
                    index[pair] = key
        return index

    def buildDir(
        self, include_vendors: bool = True, include_contacts: bool = True
    ) -> Dict[str, Dict[str, Any]]:
        """Compile unified contact records across shards, ledger, and handles."""
        records = self._loadRecords(
            include_vendors=include_vendors, include_contacts=include_contacts
        )
        by_key = {str(r["key"]): r for r in records}
        overlays = self.loadOverlay()
        ledger = self.upsert_mgr.loadLedger()
        ledger_entries = ledger.get("entries") or {}

        all_keys = list(dict.fromkeys([*by_key.keys(), *overlays.keys()]))
        directory: Dict[str, Dict[str, Any]] = {}
        for key in all_keys:
            directory[key] = self._buildEntry(
                rec=by_key.get(key),
                key=key,
                overlay=overlays.get(key) or {},
                ledger_slot=ledger_entries.get(key) or {},
            )
        self._verifyNoCollisions(directory)
        return directory

    def _mergeOverlayPatch(
        self,
        cur: Dict[str, Any],
        handles: Optional[Mapping[str, Any]],
        preferred_channel: Optional[str],
        campaign_profile: Optional[str],
        dossier_files: Optional[Sequence[str]],
        name: str,
        primary_category: str,
        roles: Optional[Sequence[str]],
    ) -> Dict[str, Any]:
        """Apply incoming handle and metadata updates onto overlay record."""
        cur_handles = dict(cur.get("handles") or {})
        for chan, raw_vals in (handles or {}).items():
            norm_chan = self.normalizeChannel(chan)
            merged = list(cur_handles.get(norm_chan) or [])
            for val in self._normalizeHandleList(norm_chan, raw_vals):
                if val not in merged:
                    merged.append(val)
            cur_handles[norm_chan] = merged
        cur["handles"] = cur_handles

        if preferred_channel is not None and str(preferred_channel).strip():
            cur["preferred_channel"] = self.normalizeChannel(preferred_channel)
        if campaign_profile is not None and str(campaign_profile).strip():
            cur["campaign_profile"] = str(campaign_profile).strip()
        if dossier_files is not None:
            cur["dossier_files"] = [
                str(x).strip() for x in dossier_files if str(x).strip()
            ]
        if name.strip():
            cur["name"] = name.strip()
        if primary_category.strip():
            cur["primary_category"] = self.config.validateCategory(
                primary_category
            )
        if roles is not None:
            cur["roles"] = [self.config.validateCategory(r) for r in roles]
        return cur

    def upsertHandles(
        self,
        contact_key: str,
        handles: Optional[Mapping[str, Any]] = None,
        preferred_channel: Optional[str] = None,
        campaign_profile: Optional[str] = None,
        dossier_files: Optional[Sequence[str]] = None,
        name: str = "",
        primary_category: str = "",
        roles: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Validate and persist multi-channel handles without collisions."""
        clean_key = str(contact_key or "").strip()
        if not clean_key:
            raise ValueError("contact_key cannot be empty.")

        overlays = self.loadOverlay()
        cur = self._mergeOverlayPatch(
            dict(overlays.get(clean_key) or {}),
            handles,
            preferred_channel,
            campaign_profile,
            dossier_files,
            name,
            primary_category,
            roles,
        )
        cand_overlays = dict(overlays)
        cand_overlays[clean_key] = cur
        by_key = {str(r["key"]): r for r in self._loadRecords()}
        ledger_entries = self.upsert_mgr.loadLedger().get("entries") or {}
        all_keys = dict.fromkeys([*by_key.keys(), *cand_overlays.keys()])
        trial_dir = {
            k: self._buildEntry(
                by_key.get(k),
                k,
                cand_overlays.get(k) or {},
                ledger_entries.get(k) or {},
            )
            for k in all_keys
        }
        self._verifyNoCollisions(trial_dir)
        writer = _commonCls(workspace, "AtomicFileWriter")
        writer.write_json_atomic(self.handlesPath, {"contacts": cand_overlays})
        return trial_dir[clean_key]

    def resolveByHandle(
        self,
        channel: str,
        raw_handle: str,
        directory: Optional[Mapping[str, Dict[str, Any]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Resolve an inbound (channel, handle) pair to its unique contact."""
        norm_chan = self.normalizeChannel(channel)
        norm_handle = self.normalizeHandle(norm_chan, raw_handle)
        active_dir = directory if directory is not None else self.buildDir()
        index = self._verifyNoCollisions(active_dir)
        hit_key = index.get((norm_chan, norm_handle))
        return dict(active_dir[hit_key]) if hit_key is not None else None

    def resolveTarget(
        self,
        contact_key: str,
        requested_channel: Optional[str] = None,
        directory: Optional[Mapping[str, Dict[str, Any]]] = None,
    ) -> Tuple[str, str, Dict[str, Any]]:
        """Return (channel, handle, entry) for outbound routing on contact."""
        active_dir = directory if directory is not None else self.buildDir()
        clean_key = str(contact_key or "").strip()
        if clean_key not in active_dir:
            raise ValueError(
                f"Unknown contact_key {clean_key!r} in ContactDir."
            )
        entry = dict(active_dir[clean_key])
        handles = entry.get("handles") or {}

        if requested_channel is not None and str(requested_channel).strip():
            target_chan = self.normalizeChannel(requested_channel)
            chan_list = handles.get(target_chan) or []
            if not chan_list:
                raise ValueError(
                    f"Contact {clean_key!r} has no verified "
                    f"{target_chan} handle."
                )
            return target_chan, str(chan_list[0]), entry

        pref = str(entry.get("preferred_channel") or "email")
        pref_list = handles.get(pref) or []
        if pref_list:
            return pref, str(pref_list[0]), entry

        for fallback in self.CHANNELS:
            fb_list = handles.get(fallback) or []
            if fb_list:
                return fallback, str(fb_list[0]), entry

        raise ValueError(
            f"Contact {clean_key!r} has zero configured channel handles."
        )

    # Backward-compatible snake_case aliases for CLI and switchboard callers.
    handles_path = handlesPath
    normalize_channel = normalizeChannel
    normalize_handle = normalizeHandle
    _extract_phone_list = _extractPhones
    _normalize_handle_list = _normalizeHandleList
    load_handles_overlay = loadOverlay
    _load_source_records = _loadRecords
    _build_single_entry = _buildEntry
    _verify_no_handle_collisions = _verifyNoCollisions
    build_directory = buildDir
    upsert_channel_handles = upsertHandles
    resolve_by_handle = resolveByHandle
    resolve_outbound_target = resolveTarget
