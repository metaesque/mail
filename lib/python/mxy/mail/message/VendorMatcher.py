"""Cross-project email ownership matcher and shared-inbox disambiguator."""

"""Cross-project email ownership matcher and shared-inbox disambiguator."""

import re
from typing import Dict, List, Optional, Set, Tuple

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # ProjectConfig, Watchlist


class VendorMatcher:
    """Matches parsed RFC822 messages to project-isolated vendor threads."""

    CAMPAIGN_REF_TOKEN_RE = re.compile(
        r"\b([A-Z][A-Z0-9_-]*-20\d{2})-([0-9]{2}[A-Za-z]?_[A-Za-z0-9_]+)\b"
    )
    _STOP_WORDS = {
        "request",
        "budgetary",
        "quotation",
        "invitation",
        "propose",
        "southern",
        "alberta",
        "compute",
        "corp",
        "hays",
        "energy",
        "team",
        "group",
        "canada",
        "events",
        "event",
    }

    @classmethod
    def extractRefPrefixes(cls, text: str) -> Set[str]:
        """Extract uppercase campaign reference prefixes from message text."""
        if not text:
            return set()
        return {
            m.group(1).upper()
            for m in cls.CAMPAIGN_REF_TOKEN_RE.finditer(text)
        }

    @staticmethod
    def sharedIdentifiers(
        records: List[dict],
    ) -> Tuple[Dict[str, int], Dict[str, int]]:
        """Count domain and email frequency across records for shared contacts."""
        domain_counts: Dict[str, int] = {}
        email_counts: Dict[str, int] = {}
        for rec in records:
            for dom in rec["vendor_domains"]:
                domain_counts[dom] = domain_counts.get(dom, 0) + 1
            for addr in rec["all_known_emails"]:
                email_counts[addr] = email_counts.get(addr, 0) + 1
        return domain_counts, email_counts

    @classmethod
    def scoreSharedText(cls, text: str, record: dict) -> int:
        """Score keyword overlap when disambiguating shared vendor domains."""
        t_low = text.lower()
        hdr = (
            f"{record['rfq_id']} {record['category_title']} "
            f"{record['vendor_name']}"
        ).lower()
        tokens = set(re.findall(r"[a-z0-9]{4,}", hdr))
        return sum(1 for tok in (tokens - cls._STOP_WORDS) if tok in t_low)

    @classmethod
    def _checkProjectAndRefs(
        cls,
        parsed_msg: dict,
        record: dict,
        config: Optional[core.ProjectConfig],
    ) -> Optional[bool]:
        """Return bool when headers or ref tokens conclusively decide match."""
        target_proj = str(
            record.get("project_slug")
            or (config.project_slug if config else "")
        ).strip().lower()
        msg_proj = str(parsed_msg.get("x_wmc_project") or "").strip().lower()
        if msg_proj and target_proj and msg_proj != target_proj:
            return False

        allow_legacy = bool(
            config.emit_legacy_hcip_headers
            if config is not None
            else record.get("emit_legacy_hcip_headers", False)
        )
        if parsed_msg.get("has_legacy_hcip_only") and not allow_legacy:
            return False

        ref_id = str(record.get("rfq_ref_id", ""))
        ref_prefix = str(
            record.get("ref_prefix") or (config.ref_prefix if config else "")
        ).strip()
        x_key = parsed_msg.get("x_rfq_key", "")
        full_body = parsed_msg.get("full_body", "")
        body_prefixes = cls.extractRefPrefixes(full_body)
        if ref_prefix and body_prefixes:
            if any(p != ref_prefix.upper() for p in body_prefixes) and (
                not ref_id or ref_id not in full_body
            ):
                return False
        if x_key == record["key"]:
            return True
        if x_key and x_key != record["key"]:
            return False
        if ref_id and ref_id in full_body:
            return True
        if (
            ref_prefix
            and f"{ref_prefix}-" in full_body
            and ref_id not in full_body
        ):
            return False
        return None

    @staticmethod
    def _extractHeaderTargets(
        parsed_msg: dict,
        record: dict,
        config: Optional[core.ProjectConfig],
    ) -> Tuple[Set[str], Set[str]]:
        """Collect non-self email addresses and corporate domains from msg."""
        pkg_cat = catalog.PackageCatalog
        extra_self = (
            ()
            if config is not None
            else (
                str(record.get("sender_email") or pkg_cat.GMAIL_USER),
                *pkg_cat.parseEmails(record.get("cc", "")),
            )
        )
        policy = core.IdentityPolicy.fromConfig(
            config, extra_addresses=extra_self
        )
        raw_addrs = (
            pkg_cat.parseEmails(parsed_msg.get("from", ""))
            + pkg_cat.parseEmails(parsed_msg.get("to", ""))
            + pkg_cat.parseEmails(parsed_msg.get("cc", ""))
            + list(parsed_msg.get("bounced_emails", []))
        )
        all_hdr_addrs = set(policy.filterExternalAddrs(raw_addrs))
        excl_doms = pkg_cat.CONSUMER_AND_SELF_DOMAINS | set(policy.allDomains())
        all_hdr_doms = {
            a.split("@")[-1] for a in all_hdr_addrs if "@" in a
        } - excl_doms
        return all_hdr_addrs, all_hdr_doms

    @classmethod
    def _winsSharedTiebreak(
        cls,
        parsed_msg: dict,
        record: dict,
        all_records: List[dict],
        shared_info: Tuple[Dict[str, int], Dict[str, int]],
        matched_addrs: Set[str],
        matched_doms: Set[str],
    ) -> bool:
        """Return True when record ties or outscores siblings on shared inbox."""
        domain_counts, email_counts = shared_info
        has_unique_addr = any(
            email_counts.get(a, 0) == 1 for a in matched_addrs
        )
        has_unique_dom = any(
            domain_counts.get(d, 0) == 1 for d in matched_doms
        )
        if has_unique_addr or has_unique_dom:
            return True
        probe = (
            f"{parsed_msg.get('subject', '')}\n"
            f"{parsed_msg.get('delta_body', '')}"
        )
        my_score = cls.scoreSharedText(probe, record)
        siblings = [
            sib
            for sib in all_records
            if sib["key"] != record["key"]
            and (
                (set(sib["all_known_emails"]) & matched_addrs)
                or (set(sib["vendor_domains"]) & matched_doms)
            )
        ]
        best_sib = max(
            (cls.scoreSharedText(probe, sib) for sib in siblings), default=0
        )
        return best_sib <= my_score

    @classmethod
    def _matchesWatchlist(
        cls,
        parsed_msg: dict,
        record: dict,
        all_records: Optional[List[dict]],
        watchlist: core.Watchlist,
        wl_rules: Optional[List[dict]] = None,
    ) -> bool:
        """Evaluate scoped and unscoped watchlist rules without vendor bleed."""
        key = str(record.get("key") or "")
        scoped_hits = watchlist.matchesEntry(
            parsed_msg,
            target_key=key,
            include_unscoped=False,
            rules=wl_rules,
        )
        if scoped_hits:
            return True
        all_hits = watchlist.matchesEntry(
            parsed_msg,
            target_key=key,
            include_unscoped=True,
            rules=wl_rules,
        )
        unscoped = [r for r in all_hits if not str(r.get("target_key") or "").strip()]
        if not unscoped:
            return False
        if not all_records or len(all_records) <= 1:
            return True
        probe = (
            f"{parsed_msg.get('subject', '')}\n"
            f"{parsed_msg.get('delta_body', '')}"
        )
        my_score = cls.scoreSharedText(probe, record)
        if my_score <= 0:
            return False
        best_other = max(
            (
                cls.scoreSharedText(probe, sib)
                for sib in all_records
                if sib.get("key") != key
            ),
            default=0,
        )
        return my_score >= best_other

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
        verdict = cls._checkProjectAndRefs(parsed_msg, record, config)
        if verdict is not None:
            return verdict

        known_addrs = set(record["all_known_emails"])
        known_doms = set(record["vendor_domains"])
        hdr_addrs, hdr_doms = cls._extractHeaderTargets(
            parsed_msg, record, config
        )
        if record.get("external_thread"):
            if not known_addrs and not known_doms:
                return True
            if (hdr_addrs & known_addrs) or (hdr_doms & known_doms):
                return True
            if watchlist is not None:
                return cls._matchesWatchlist(
                    parsed_msg, record, all_records, watchlist, wl_rules=wl_rules
                )
            return False

        if parsed_msg.get("direction") == "BOUNCE_DSN":
            policy = core.IdentityPolicy.fromConfig(config)
            b_addrs = set(
                policy.filterExternalAddrs(parsed_msg.get("bounced_emails", []))
            )
            excl_doms = catalog.PackageCatalog.CONSUMER_AND_SELF_DOMAINS | set(
                policy.allDomains()
            )
            b_doms = {a.split("@")[-1] for a in b_addrs if "@" in a} - excl_doms
            matched_addrs = b_addrs & known_addrs
            matched_doms = b_doms & known_doms
        else:
            matched_addrs = hdr_addrs & known_addrs
            matched_doms = hdr_doms & known_doms

        if not matched_addrs and not matched_doms:
            if watchlist is not None:
                return cls._matchesWatchlist(
                    parsed_msg, record, all_records, watchlist, wl_rules=wl_rules
                )
            return False
        if all_records and shared_info:
            return cls._winsSharedTiebreak(
                parsed_msg,
                record,
                all_records,
                shared_info,
                matched_addrs,
                matched_doms,
            )
        return True

    extract_reference_prefixes = extractRefPrefixes
    compute_shared_identifiers = sharedIdentifiers
    score_shared_vendor_text = scoreSharedText
    message_belongs_to_vendor = belongsToVendor
