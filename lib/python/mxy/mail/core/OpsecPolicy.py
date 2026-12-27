"""Multi-category OPSEC policy resolver and project manifest summarizer."""

from typing import Any, Dict, List, Optional, Sequence, Tuple

from mxy.core import mail as common_mail  # OpsecGuard


class OpsecPolicy:
    """Computes strictest-union OPSEC policies and summarizes manifests."""

    @classmethod
    def categoryPreset(cls, config: Any, category: str) -> Dict[str, Any]:
        """Return resolved preset dictionary for a contact category."""
        norm = config.normalizeCategory(category) or "advisor"
        is_vendor = norm == "vendor"
        default_sender = (
            config.sender_display
            if is_vendor
            else f"Wade Holst <{config.gmail_user}>"
        )
        raw_preset = config.contact_categories.get(norm, {})
        title_fallback = f"{norm.capitalize()} Outreach"
        return {
            "category": norm,
            "category_title": str(
                raw_preset.get("category_title") or title_fallback
            ).strip(),
            "mode": str(raw_preset.get("mode") or "outreach").strip().lower(),
            "sender_display": (
                str(raw_preset.get("sender_display", default_sender)).strip()
                or default_sender
            ),
            "sender_company": str(
                raw_preset.get("sender_company", "")
            ).strip(),
            "gmail_cc": str(
                raw_preset.get(
                    "gmail_cc", config.gmail_cc if is_vendor else ""
                )
            ).strip(),
            "omit_ref_footer": bool(
                raw_preset.get("omit_ref_footer", not is_vendor)
            ),
            "opsec_tier": int(
                raw_preset.get(
                    "opsec_tier", config.DEFAULT_TIER_MAP.get(norm, 2)
                )
            ),
            "forbidden_outbound_substrings": tuple(
                raw_preset.get("forbidden_outbound_substrings") or ()
            ),
            "always_forbidden_outbound_substrings": tuple(
                raw_preset.get("always_forbidden_outbound_substrings") or ()
            ),
            "draft_prompt_rules": tuple(
                raw_preset.get("draft_prompt_rules") or ()
            ),
        }

    @staticmethod
    def _unionForbiddenTerms(
        config: Any,
        hat_presets: Sequence[Dict[str, Any]],
        explicit_tier: Optional[int],
        relax_pre_nda: bool,
        extra_forbidden: Sequence[str],
    ) -> Tuple[str, ...]:
        """Collect deduplicated forbidden substrings across active hats."""
        groups: List[Sequence[str]] = [config.forbidden_outbound_substrings]
        if explicit_tier != 4:
            for hp in hat_presets:
                groups.append(
                    hp.get("always_forbidden_outbound_substrings") or ()
                )
        if not relax_pre_nda:
            for hp in hat_presets:
                groups.append(hp.get("forbidden_outbound_substrings") or ())
        groups.append(extra_forbidden or ())
        return common_mail.OpsecGuard.unionForbidden(*groups)

    @classmethod
    def resolvePolicy(
        cls,
        config: Any,
        primary_category: str,
        roles: Sequence[str] = (),
        nda_signed: bool = False,
        explicit_opsec_tier: Optional[int] = None,
        extra_forbidden: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """Compute strictest-union OPSEC policy across primary and roles."""
        norm_primary = config.normalizeCategory(primary_category) or "advisor"
        hats: List[str] = [norm_primary]
        for role in roles or ():
            norm_role = config.normalizeCategory(role)
            if norm_role and norm_role not in hats:
                hats.append(norm_role)

        primary_preset = cls.categoryPreset(config, norm_primary)
        hat_presets = [cls.categoryPreset(config, h) for h in hats]
        strictest_tier = min(
            (int(p["opsec_tier"]) for p in hat_presets),
            default=int(primary_preset["opsec_tier"]),
        )
        if explicit_opsec_tier is not None:
            eff_tier = int(explicit_opsec_tier)
            relax_pre_nda = eff_tier >= 3
        elif nda_signed:
            eff_tier = max(strictest_tier, int(primary_preset["opsec_tier"]), 3)
            relax_pre_nda = True
        else:
            eff_tier = strictest_tier
            relax_pre_nda = False

        forbid_union = cls._unionForbiddenTerms(
            config, hat_presets, explicit_opsec_tier, relax_pre_nda, extra_forbidden
        )
        rules_union: List[str] = []
        for hp in hat_presets:
            for rule in hp.get("draft_prompt_rules") or ():
                clean_r = str(rule or "").strip()
                if clean_r and clean_r not in rules_union:
                    rules_union.append(clean_r)
        if not rules_union:
            rules_union.extend(config.draft_prompt_rules)

        return {
            "primary_category": norm_primary,
            "hats": tuple(hats),
            "category_title": primary_preset["category_title"],
            "mode": primary_preset["mode"],
            "sender_display": primary_preset["sender_display"],
            "sender_company": primary_preset["sender_company"],
            "gmail_cc": primary_preset["gmail_cc"],
            "omit_ref_footer": primary_preset["omit_ref_footer"],
            "opsec_tier": eff_tier,
            "nda_signed": bool(nda_signed),
            "forbidden_outbound_substrings": forbid_union,
            "draft_prompt_rules": tuple(rules_union),
        }

    @classmethod
    def findViolations(
        cls,
        forbidden: Sequence[str],
        subject: str = "",
        plain_body: str = "",
        html_body: str = "",
    ) -> List[Tuple[str, str]]:
        """Return (field_name, term) pairs for forbidden outbound matches."""
        return common_mail.OpsecGuard.findViolations(
            forbidden,
            subject=subject,
            plain_body=plain_body,
            html_body=html_body,
        )

    @classmethod
    def validateOutbound(
        cls,
        config: Any,
        subject: str = "",
        plain_body: str = "",
        html_body: str = "",
        context_label: str = "",
        extra_forbidden: Sequence[str] = (),
        override_forbidden: Optional[Sequence[str]] = None,
    ) -> None:
        """Raise ValueError when outbound text contains forbidden terms."""
        extra_src = (
            override_forbidden
            if override_forbidden is not None
            else (extra_forbidden or ())
        )
        combined = common_mail.OpsecGuard.unionForbidden(
            config.forbidden_outbound_substrings, extra_src
        )
        cls.checkOutbound(
            combined,
            subject=subject,
            plain_body=plain_body,
            html_body=html_body,
            context_label=context_label,
            scope_label=str(config.project_slug),
        )

    @classmethod
    def checkOutbound(
        cls,
        forbidden: Sequence[str],
        subject: str = "",
        plain_body: str = "",
        html_body: str = "",
        context_label: str = "",
        scope_label: str = "",
    ) -> None:
        """Raise ValueError when outbound text matches forbidden terms."""
        common_mail.OpsecGuard.checkOutbound(
            forbidden,
            subject=subject,
            plain_body=plain_body,
            html_body=html_body,
            context_label=context_label,
            scope_label=scope_label,
        )

    @staticmethod
    def extractManifestSpecs(
        collections: Dict[str, Any]
    ) -> Dict[str, Dict[str, str]]:
        """Extract declarative collection path mappings from a manifest."""
        spec_keys = (
            "manifest_path",
            "topics_dir",
            "deliverables_dir",
            "bom_json",
            "source_json",
            "compiled_xlsx",
            "renders_dir",
            "gantt_json",
            "corp_dot",
            "schematic_dot",
        )
        specs: Dict[str, Dict[str, str]] = {}
        for sec_name, sec_val in collections.items():
            if sec_name == "notes" or not isinstance(sec_val, dict):
                continue
            mapped = {
                k: str(sec_val[k]).strip()
                for k in spec_keys
                if str(sec_val.get(k) or "").strip()
            }
            if mapped:
                specs[str(sec_name)] = mapped
        return specs

    @staticmethod
    def _summarizeSiteCad(raw_cad: Any) -> Dict[str, Any]:
        """Summarize optional site_cad defaults from a project manifest."""
        if not isinstance(raw_cad, dict):
            return {}
        return {
            "schema_version": str(raw_cad.get("schema_version") or ""),
            "default_site_id": str(raw_cad.get("default_site_id") or ""),
            "default_preset": str(raw_cad.get("default_preset") or ""),
            "default_quarter": str(raw_cad.get("default_quarter") or ""),
            "default_corner": str(raw_cad.get("default_corner") or ""),
            "presets": tuple(str(p) for p in (raw_cad.get("presets") or ())),
            "threshold_m": float(
                raw_cad.get("solar_dc_takeoff_manhattan_threshold_m") or 0.0
            ),
        }

    @staticmethod
    def _extractManifestNotes(
        coll_dict: Dict[str, Any]
    ) -> Tuple[Dict[str, str], ...]:
        """Extract authored note items from manifest collections."""
        notes_block = coll_dict.get("notes")
        if not isinstance(notes_block, dict):
            return ()
        notes_list: List[Dict[str, str]] = []
        for item in notes_block.get("items") or ():
            if isinstance(item, dict) and str(item.get("path") or "").strip():
                notes_list.append(
                    {
                        "id": str(item.get("id") or ""),
                        "path": str(item.get("path") or "").strip(),
                        "format": str(item.get("format") or ""),
                        "summary": str(item.get("summary") or "").strip(),
                    }
                )
        return tuple(notes_list)

    @classmethod
    def summarizeManifest(
        cls, raw_manifest: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Summarize manifest notes, site_cad defaults, and specs."""
        if not isinstance(raw_manifest, dict):
            return {
                "present": False,
                "schema_version": "",
                "manifest_id": "",
                "project": "",
                "title": "",
                "entities": (),
                "site_cad": {},
                "notes": (),
                "specs": {},
            }
        entities = tuple(
            str(ent.get("legal_name") or "").strip()
            for ent in (raw_manifest.get("corporate_entities") or ())
            if isinstance(ent, dict)
            and str(ent.get("legal_name") or "").strip()
        )
        collections = raw_manifest.get("collections")
        coll_dict = collections if isinstance(collections, dict) else {}
        return {
            "present": True,
            "schema_version": str(raw_manifest.get("schema_version") or ""),
            "manifest_id": str(raw_manifest.get("manifest_id") or ""),
            "project": str(raw_manifest.get("project") or ""),
            "title": str(raw_manifest.get("title") or ""),
            "entities": entities,
            "site_cad": cls._summarizeSiteCad(raw_manifest.get("site_cad")),
            "notes": cls._extractManifestNotes(coll_dict),
            "specs": cls.extractManifestSpecs(coll_dict),
        }
