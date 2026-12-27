"""Per-project RFQ campaign config loader and multi-category OPSEC guard."""

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import (
    Any,
    ClassVar,
    Dict,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from .IdentityPolicy import IdentityPolicy
from .OpsecPolicy import OpsecPolicy


@dataclass(frozen=True)
class ProjectConfig:
    """Declarative campaign settings loaded from data/rfq/rfq_config.json."""

    KNOWN_CONTACT_CATEGORIES: ClassVar[Tuple[str, ...]] = (
        "advisor",
        "community",
        "expert",
        "tenant",
        "investor",
        "lender",
        "government",
        "counsel",
        "family",
        "vendor",
        "candidate",
    )

    CATEGORY_ALIASES: ClassVar[Dict[str, str]] = {
        "advisors": "advisor",
        "communities": "community",
        "experts": "expert",
        "tenants": "tenant",
        "investors": "investor",
        "lenders": "lender",
        "governments": "government",
        "counsels": "counsel",
        "families": "family",
        "vendors": "vendor",
        "candidates": "candidate",
    }

    DEFAULT_TIER_MAP: ClassVar[Dict[str, int]] = {
        "community": 1,
        "vendor": 1,
        "tenant": 2,
        "government": 2,
        "expert": 2,
        "lender": 2,
        "investor": 2,
        "candidate": 2,
        "advisor": 3,
        "counsel": 4,
        "family": 4,
    }

    project_slug: str = "project"
    report_title: str = "Project"
    quotes_report_heading: str = ""
    gmail_user: str = "wade@hq.example.com"
    gmail_cc: str = ""
    sender_display: str = "Wade Holst <wade@hq.example.com>"
    gmail_label: str = "WMC-RFQ"
    ref_prefix: str = "WMC-RFQ"
    ref_label: str = "Reference"
    subject_prefix: str = "Request for Quotation"
    subject_template: str = (
        "{subject_prefix} - {category_title} "
        "({sender_company} - {vendor_subj_label})"
    )
    default_deadline: str = ""
    message_id_prefix: str = "wmc"
    message_id_domain: str = "hq.example.com"
    currency: str = "USD"
    fx_cad_per_usd: float = 1.38
    state_in_domain_dir: bool = True
    emit_legacy_hcip_headers: bool = False
    capture_channel: str = "FILE"
    email_voice_rule: str = ""
    signature_example: str = ""
    signature_exact_matches: Tuple[str, ...] = (
        "Wade Holst, Ph.D.",
        "Wade Holst",
    )
    signature_prefix_matches: Tuple[str, ...] = ("**Wade Holst",)
    draft_prompt_rules: Tuple[str, ...] = field(default_factory=tuple)
    forbidden_outbound_substrings: Tuple[str, ...] = field(
        default_factory=tuple
    )
    bom_source: str = ""
    package_baselines: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    contact_categories: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    compute_variants: Dict[str, Any] = field(default_factory=dict)

    watchlist: Dict[str, Any] = field(default_factory=dict)
    first_party_domains: Tuple[str, ...] = field(default_factory=tuple)
    first_party_addresses: Tuple[str, ...] = field(default_factory=tuple)
    use_default_first_party: bool = True

    @classmethod
    def normalizeCategory(cls, raw_category: str) -> str:
        """Normalize singular or plural category token to singular slug."""
        clean = str(raw_category or "").strip().lower().replace("-", "_")
        return cls.CATEGORY_ALIASES.get(clean, clean)

    @classmethod
    def validateCategory(cls, raw_category: str) -> str:
        """Normalize and validate category against KNOWN_CONTACT_CATEGORIES."""
        norm = cls.normalizeCategory(raw_category)
        if norm not in cls.KNOWN_CONTACT_CATEGORIES:
            allowed = ", ".join(cls.KNOWN_CONTACT_CATEGORIES)
            raise ValueError(
                f"Unknown contact category {raw_category!r}; "
                f"expected one of: {allowed}"
            )
        return norm

    @classmethod
    def defaultForProject(
        cls, domain_project: str = "project"
    ) -> "ProjectConfig":
        """Return project-neutral baseline settings for test fixtures."""
        slug = (domain_project or "project").strip() or "project"
        upper = slug.upper().replace("-", "_")
        return cls(
            project_slug=slug,
            report_title=slug.upper(),
            gmail_label=f"{upper}-RFQ",
            ref_prefix=f"{upper}-RFQ",
            message_id_prefix=slug.lower(),
            state_in_domain_dir=True,
            emit_legacy_hcip_headers=False,
        )

    @staticmethod
    def _normalizeComputeVariants(raw_cv: Any) -> Dict[str, Any]:
        """Deep-copy compute_variants modes and SKU baseline maps."""
        if not isinstance(raw_cv, dict) or not raw_cv:
            return {}
        modes_out: Dict[str, Dict[str, Any]] = {}
        raw_modes = raw_cv.get("modes")
        if isinstance(raw_modes, dict):
            for m_key, m_val in raw_modes.items():
                if not isinstance(m_val, dict):
                    continue
                skus_out: Dict[str, Any] = {}
                for s_key, s_val in m_val.items():
                    if not isinstance(s_val, dict):
                        continue
                    entry = dict(s_val)
                    for sub_k in (
                        "enclosure",
                        "package_baselines_usd",
                        "package_deltas_vs_default_usd",
                    ):
                        if isinstance(entry.get(sub_k), dict):
                            entry[sub_k] = dict(entry[sub_k])
                    skus_out[str(s_key)] = entry
                modes_out[str(m_key)] = skus_out
        out = dict(raw_cv)
        out["modes"] = modes_out
        return out

    @classmethod
    def _copyCategories(
        cls, raw_categories: Any
    ) -> Dict[str, Dict[str, Any]]:
        """Normalize and copy per-category OPSEC preset dictionaries."""
        if not isinstance(raw_categories, dict):
            return {}
        categories_copy: Dict[str, Dict[str, Any]] = {}
        list_keys = (
            "forbidden_outbound_substrings",
            "always_forbidden_outbound_substrings",
            "draft_prompt_rules",
        )
        for cat_key, cat_val in raw_categories.items():
            if not isinstance(cat_val, dict):
                continue
            norm_cat = cls.normalizeCategory(cat_key)
            if not norm_cat:
                continue
            cat_entry = dict(cat_val)
            for list_key in list_keys:
                raw_seq = cat_entry.get(list_key)
                if isinstance(raw_seq, (list, tuple)):
                    cat_entry[list_key] = [
                        str(x).strip() for x in raw_seq if str(x).strip()
                    ]
            categories_copy[norm_cat] = cat_entry
        return categories_copy

    @staticmethod
    def _copyWatchlist(raw_wl: Any) -> Dict[str, Any]:
        """Deep-copy and normalize optional declarative watchlist config."""
        if not isinstance(raw_wl, dict) or not raw_wl:
            return {}
        out: Dict[str, Any] = {}
        raw_rules = raw_wl.get("rules")
        if isinstance(raw_rules, list):
            out["rules"] = [
                dict(entry) for entry in raw_rules if isinstance(entry, dict)
            ]
        for list_key in (
            "emails",
            "domains",
            "subjects",
            "message_ids",
            "gmail_labels",
            "labels",
        ):
            raw_seq = raw_wl.get(list_key)
            if isinstance(raw_seq, (list, tuple)):
                cleaned = [
                    str(item).strip() for item in raw_seq if str(item).strip()
                ]
                if cleaned:
                    out[list_key] = cleaned
        return out

    @staticmethod
    def _cleanStrTuple(
        items: Any, strip_each: bool = True
    ) -> Tuple[str, ...]:
        """Convert iterable of values into non-empty string tuple."""
        out: List[str] = []
        for val in items or ():
            text = str(val)
            if text.strip():
                out.append(text.strip() if strip_each else text)
        return tuple(out)

    @staticmethod
    def _pickStr(
        raw: Dict[str, Any], key: str, fallback: str = "", rstrip: str = ""
    ) -> str:
        """Read stripped string field with optional trailing-char trim."""
        val = str(raw.get(key, fallback)).strip()
        if rstrip:
            val = val.rstrip(rstrip)
        return val or fallback

    @classmethod
    def fromDict(cls, raw: Dict[str, Any], domain_project: str = "project") -> "ProjectConfig":
        """Hydrate ProjectConfig from parsed JSON over neutral defaults."""
        base = cls.defaultForProject(domain_project)
        if not isinstance(raw, dict):
            return base
        raw_base = raw.get("package_baselines")
        baselines = (
            { str(k): dict(v) for k, v in raw_base.items() if isinstance(v, dict) }
            if isinstance(raw_base, dict) else {}
        )
        cap = str(raw.get("capture_channel", base.capture_channel)).strip()
        cap_up = cap.upper() if cap.upper() in ("FILE", "JSON") else ""
        cur = str(raw.get("currency", base.currency)).strip().upper()
        return cls(
            project_slug=cls._pickStr(raw, "project_slug", base.project_slug),
            report_title=cls._pickStr(raw, "report_title", base.report_title),
            quotes_report_heading=str(
                raw.get("quotes_report_heading", base.quotes_report_heading)
            ).strip(),
            gmail_user=cls._pickStr(raw, "gmail_user", base.gmail_user),
            gmail_cc=str(raw.get("gmail_cc", base.gmail_cc)).strip(),
            sender_display=cls._pickStr(
                raw, "sender_display", base.sender_display
            ),
            gmail_label=cls._pickStr(raw, "gmail_label", base.gmail_label),
            ref_prefix=cls._pickStr(
                raw, "ref_prefix", base.ref_prefix, rstrip="-"
            ),
            ref_label=cls._pickStr(
                raw, "ref_label", base.ref_label, rstrip=":"
            ),
            subject_prefix=cls._pickStr(
                raw, "subject_prefix", base.subject_prefix
            ),
            subject_template=cls._pickStr(
                raw, "subject_template", base.subject_template
            ),
            default_deadline=str(
                raw.get("default_deadline", base.default_deadline)
            ).strip(),
            message_id_prefix=cls._pickStr(
                raw, "message_id_prefix", base.message_id_prefix
            ),
            message_id_domain=cls._pickStr(
                raw, "message_id_domain", base.message_id_domain
            ),
            currency=cur or base.currency,
            fx_cad_per_usd=float(
                raw.get("fx_cad_per_usd", base.fx_cad_per_usd)
            ),
            state_in_domain_dir=bool(
                raw.get("state_in_domain_dir", base.state_in_domain_dir)
            ),
            emit_legacy_hcip_headers=bool(
                raw.get(
                    "emit_legacy_hcip_headers", base.emit_legacy_hcip_headers
                )
            ),
            capture_channel=cap_up or base.capture_channel,
            email_voice_rule=str(
                raw.get("email_voice_rule", base.email_voice_rule)
            ).strip(),
            signature_example=str(
                raw.get("signature_example", base.signature_example)
            ).strip(),
            signature_exact_matches=cls._cleanStrTuple(
                raw.get(
                    "signature_exact_matches", base.signature_exact_matches
                )
            ),
            signature_prefix_matches=cls._cleanStrTuple(
                raw.get(
                    "signature_prefix_matches", base.signature_prefix_matches
                )
            ),
            draft_prompt_rules=cls._cleanStrTuple(
                raw.get("draft_prompt_rules", base.draft_prompt_rules),
                strip_each=False,
            ),
            forbidden_outbound_substrings=cls._cleanStrTuple(
                raw.get(
                    "forbidden_outbound_substrings",
                    base.forbidden_outbound_substrings,
                )
            ),
            bom_source=str(raw.get("bom_source", base.bom_source)).strip(),
            package_baselines=baselines,
            contact_categories=cls._copyCategories(
                raw.get("contact_categories")
            ),
            compute_variants=cls._normalizeComputeVariants(
                raw.get("compute_variants")
            ),
            watchlist=cls._copyWatchlist(raw.get("watchlist")),
            first_party_domains=cls._cleanStrTuple(
                raw.get("first_party_domains", base.first_party_domains)
            ),
            first_party_addresses=cls._cleanStrTuple(
                raw.get("first_party_addresses", base.first_party_addresses)
            ),
            use_default_first_party=bool(
                raw.get(
                    "use_default_first_party", base.use_default_first_party
                )
            ),
        )

    @classmethod
    def loadStrict(
        cls, config_path: Path, domain_project: Optional[str] = None
    ) -> "ProjectConfig":
        """Load required rfq_config.json and merge bom_source baselines."""
        resolved = Path(config_path).expanduser().resolve()
        if not resolved.is_file():
            raise FileNotFoundError(
                f"Missing required RFQ project config: {resolved}"
            )
        raw = json.loads(resolved.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"RFQ config must be a JSON object: {resolved}")

        expected = (domain_project or "").strip()
        declared = str(raw.get("project_slug") or "").strip()
        if expected and declared and declared != expected:
            raise ValueError(
                f"RFQ config project_slug mismatch in {resolved}: "
                f"expected {expected!r}, found {declared!r}."
            )
        eff_proj = expected or declared or "project"
        hydrated = cls._mergeBomSource(raw, resolved)
        return cls.fromDict(hydrated, domain_project=eff_proj)

    @staticmethod
    def _resolveBomFile(
        raw: Dict[str, Any], config_path: Path
    ) -> Tuple[Optional[Path], str]:
        """Resolve BOM JSON path preferring finance/bom.json over legacy v12."""
        bom_rel = str(raw.get("bom_source") or "").strip()
        if config_path.parent.name in ("mail", "rfq", "vendors"):
            data_dir = config_path.parent.parent
            ws_root = data_dir.parent.parent
        else:
            data_dir = config_path.parent
            ws_root = (
                config_path.parents[3]
                if len(config_path.parents) >= 4
                else config_path.parent
            )
        proj = str(raw.get("project_slug") or "").strip() or (
            data_dir.parent.name if data_dir.name == "data" else "project"
        )
        cat_bom = data_dir / "finance" / "bom.json"
        categorized: Tuple[Path, ...] = (cat_bom, data_dir / "bom.json")
        legacy: Tuple[Path, ...] = (
            data_dir / f"{proj}_bom_v12.json",
            data_dir / "hcip_bom_v12.json",
        )
        explicit: List[Path] = []
        if bom_rel and bom_rel.lower() != "manifest":
            if len(config_path.parents) >= 4:
                explicit.append(config_path.parents[3] / bom_rel)
            explicit.extend(
                (
                    ws_root / bom_rel,
                    data_dir / bom_rel,
                    config_path.parent / bom_rel,
                )
            )
        rel_name = Path(bom_rel).name.lower() if bom_rel else ""
        is_legacy_or_auto = (
            not bom_rel
            or bom_rel.lower() == "manifest"
            or rel_name.endswith("_bom_v12.json")
        )
        if not bom_rel and not cat_bom.is_file():
            return None, ""
        ordered = (
            (*categorized, *explicit, *legacy)
            if is_legacy_or_auto
            else (*explicit, *categorized, *legacy)
        )
        chosen = next((p for p in ordered if p.is_file()), None)
        if chosen is None:
            return None, bom_rel
        if chosen in explicit and not (
            is_legacy_or_auto and chosen == cat_bom
        ):
            return chosen, bom_rel
        try:
            rel_out = chosen.relative_to(ws_root).as_posix()
        except ValueError:
            rel_out = bom_rel or chosen.name
        return chosen, rel_out

    @classmethod
    def _mergeBomSource(
        cls, raw: Dict[str, Any], config_path: Path
    ) -> Dict[str, Any]:
        """Merge external bom_source baselines and compute variants into raw."""
        bom_file, eff_rel = cls._resolveBomFile(raw, config_path)
        if bom_file is None:
            return raw
        bom_doc = json.loads(bom_file.read_text(encoding="utf-8"))
        if not isinstance(bom_doc, dict):
            return raw
        bom_pkgs = bom_doc.get("rfq_package_baselines")
        bom_cv = bom_doc.get("compute_variants")
        if not isinstance(bom_pkgs, dict) and not isinstance(bom_cv, dict):
            return raw
        out = dict(raw)
        if eff_rel:
            out["bom_source"] = eff_rel
        if isinstance(bom_pkgs, dict):
            merged = dict(out.get("package_baselines") or {})
            for pkg_k, pkg_v in bom_pkgs.items():
                if isinstance(pkg_v, dict):
                    merged[str(pkg_k)] = dict(pkg_v)
            out["package_baselines"] = merged
        if not out.get("compute_variants") and isinstance(bom_cv, dict):
            out["compute_variants"] = bom_cv
        return out

    @classmethod
    def load(
        cls, config_path: Optional[Path], domain_project: str = "project"
    ) -> "ProjectConfig":
        """Load rfq_config.json if present, else return neutral defaults."""
        if config_path is not None and Path(config_path).is_file():
            return cls.loadStrict(
                Path(config_path), domain_project=domain_project
            )
        return cls.defaultForProject(domain_project)

    def categoryPreset(self, category: str) -> Dict[str, Any]:
        """Return resolved preset dictionary for a contact category."""
        return OpsecPolicy.categoryPreset(self, category)

    def resolvePolicy(
        self,
        primary_category: str,
        roles: Sequence[str] = (),
        nda_signed: bool = False,
        explicit_opsec_tier: Optional[int] = None,
        extra_forbidden: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """Compute strictest-union OPSEC policy across primary and roles."""
        return OpsecPolicy.resolvePolicy(
            self,
            primary_category=primary_category,
            roles=roles,
            nda_signed=nda_signed,
            explicit_opsec_tier=explicit_opsec_tier,
            extra_forbidden=extra_forbidden,
        )

    def validateOutbound(
        self,
        subject: str = "",
        plain_body: str = "",
        html_body: str = "",
        context_label: str = "",
        extra_forbidden: Sequence[str] = (),
        override_forbidden: Optional[Sequence[str]] = None,
    ) -> None:
        """Raise ValueError when outbound text contains forbidden terms."""
        OpsecPolicy.validateOutbound(
            self,
            subject=subject,
            plain_body=plain_body,
            html_body=html_body,
            context_label=context_label,
            extra_forbidden=extra_forbidden,
            override_forbidden=override_forbidden,
        )

    def selfAddresses(self) -> Set[str]:
        """Return lowercase sender and base CC addresses to exclude."""
        out: Set[str] = set()
        if self.gmail_user.strip():
            out.add(self.gmail_user.strip().lower())
        if self.gmail_cc.strip():
            for part in self.gmail_cc.split(","):
                clean = part.strip().lower()
                if clean:
                    out.add(clean)
        return out

    @property
    def identityPolicy(self) -> IdentityPolicy:
        """Return merged first-party IdentityPolicy for this campaign."""
        return IdentityPolicy.fromConfig(self)

    def formatRefId(self, base_key: str) -> str:
        """Format outbound campaign reference token for a vendor key."""
        return f"{self.ref_prefix}-{base_key}"

    def formatRefFooter(self, ref_id: str) -> str:
        """Format trailing reference footer line for outbound emails."""
        return f"{self.ref_label}: {ref_id}"

    def formatSubject(
        self, category_title: str, sender_company: str, vendor_subj_label: str
    ) -> str:
        """Render initial outbound RFQ subject line from subject_template."""
        return self.subject_template.format(
            subject_prefix=self.subject_prefix,
            category_title=category_title,
            sender_company=sender_company,
            vendor_subj_label=vendor_subj_label,
        )

    def buildSentQuery(self, extra_emails: Sequence[str] = ()) -> str:
        """Build Gmail X-GM-RAW search query for indexing Sent Mail."""
        parts = [
            f'subject:"{self.subject_prefix}"',
            f'"{self.ref_prefix}-"',
        ]
        for addr in extra_emails or ():
            clean = str(addr or "").strip().lower()
            if clean and "@" in clean:
                parts.append(f"to:{clean}")
        return " OR ".join(dict.fromkeys(parts))

    def buildDraftsQuery(self, extra_emails: Sequence[str] = ()) -> str:
        """Build Gmail X-GM-RAW search query for indexing Drafts."""
        parts = [
            f'subject:"{self.subject_prefix}"',
            f'"{self.ref_prefix}-"',
            'subject:"Re:"',
        ]
        for addr in extra_emails or ():
            clean = str(addr or "").strip().lower()
            if clean and "@" in clean:
                parts.append(f"to:{clean}")
        return " OR ".join(dict.fromkeys(parts))

    @staticmethod
    def _extractManifestSpecs(
        collections: Dict[str, Any]
    ) -> Dict[str, Dict[str, str]]:
        """Extract declarative collection path mappings from a manifest."""
        return OpsecPolicy.extractManifestSpecs(collections)

    @classmethod
    def summarizeManifest(
        cls, raw_manifest: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Summarize manifest notes, site_cad defaults, and specs."""
        return OpsecPolicy.summarizeManifest(raw_manifest)

    # Backward-compatible snake_case aliases for CLI and monolith callers.
    normalize_category_slug = normalizeCategory
    validate_category_slug = validateCategory
    default_for_project = defaultForProject
    _normalize_compute_variants = _normalizeComputeVariants
    from_dict = fromDict
    load_strict = loadStrict
    _merge_bom_source_into_raw = _mergeBomSource
    get_category_preset = categoryPreset
    resolve_effective_contact_policy = resolvePolicy
    validate_outbound_text = validateOutbound
    self_addresses = selfAddresses
    format_ref_id = formatRefId
    format_ref_footer_line = formatRefFooter
    format_outbound_subject = formatSubject
    build_sent_search_query = buildSentQuery
    build_drafts_search_query = buildDraftsQuery
    _extract_manifest_spec_map = _extractManifestSpecs
    summarize_project_manifest = summarizeManifest
