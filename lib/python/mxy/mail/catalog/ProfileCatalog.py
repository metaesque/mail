"""Pluggable MetaComm campaign profiles with dossier hooks and OPSEC gates."""

import json
from pathlib import Path
import string
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.core import workspace  # AtomicFileWriter, BaseWorkspacePaths
from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # HtmlRenderer


def _commonCls(pkg: Any, name: str) -> Any:
    """Resolve a mxy.core subpackage export whether module or class."""
    obj = getattr(pkg, name)
    return getattr(obj, name, obj)


class ProfileCatalog:
    """Loads built-in and custom campaign profiles with dossier OPSEC gates."""

    PROFILES_FILENAME = "campaign_profiles.json"
    BUILTIN_PROFILE_IDS: Tuple[str, ...] = (
        "vendor_rfq",
        "investor_outreach",
        "event_rsvp",
        "personal_catchup",
    )

    def __init__(
        self,
        paths: core.Paths,
        config: Optional[core.ProjectConfig] = None,
        renderer: Optional[message.HtmlRenderer] = None,
    ) -> None:
        """Bind workspace path resolver, campaign config, and prose renderer."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.config_path, domain_project=paths.domain_project
        )
        self.renderer = renderer or message.HtmlRenderer(
            sender_email=self.config.gmail_user
        )

    @property
    def profilesPath(self) -> Path:
        """Return project/data/mail/campaign_profiles.json path."""
        return self.paths.domain_rfq_dir / self.PROFILES_FILENAME

    @staticmethod
    def _makeBuiltin(
        pid: str,
        title: str,
        category: str,
        channels: List[str],
        req_subj: bool,
        weaver: bool,
        subj_tpl: str,
        body_tpl: str,
    ) -> Dict[str, Any]:
        """Construct one neutral built-in campaign profile descriptor."""
        return {
            "id": pid,
            "title": title,
            "default_category": category,
            "preferred_channels": list(channels),
            "require_subject": req_subj,
            "supports_story_weaver": weaver,
            "subject_template": subj_tpl,
            "body_template": body_tpl,
            "forbidden_terms": [],
            "context_hooks": [],
        }

    @classmethod
    def builtinProfiles(cls) -> Dict[str, Dict[str, Any]]:
        """Return neutral built-in campaign profile descriptors."""
        return {
            "vendor_rfq": cls._makeBuiltin(
                "vendor_rfq",
                "Commercial Vendor RFQ",
                "vendor",
                ["email", "sms"],
                True,
                False,
                "{subject_prefix} - {topic} ({recipient_name})",
                (
                    "Hello {greeting},\n\n{opening_line}\n\n"
                    "{scope_summary}\n\nBest regards,\n{sender_name}"
                ),
            ),
            "investor_outreach": cls._makeBuiltin(
                "investor_outreach",
                "Investor and Strategic Partner Outreach",
                "investor",
                ["email", "whatsapp", "signal"],
                False,
                True,
                "{project_title} - Strategic Briefing ({recipient_name})",
                (
                    "Hi {greeting},\n\n{opening_line}\n\n"
                    "{thesis_summary}\n\nBest,\n{sender_name}"
                ),
            ),
            "event_rsvp": cls._makeBuiltin(
                "event_rsvp",
                "Community and Milestone Event RSVP",
                "community",
                ["sms", "whatsapp", "email", "telegram"],
                False,
                True,
                "Invitation - {event_title}",
                (
                    "Hi {greeting},\n\nYou are invited to {event_title} on "
                    "{event_date} at {event_location}.\n\n{rsvp_prompt}\n\n"
                    "Warmly,\n{sender_name}"
                ),
            ),
            "personal_catchup": cls._makeBuiltin(
                "personal_catchup",
                "Personal Catch-Up and Story Weaver Check-In",
                "advisor",
                ["whatsapp", "signal", "telegram", "discord", "sms"],
                False,
                True,
                "Checking in - {recipient_name}",
                (
                    "Hey {greeting},\n\n{opening_line}\n\n"
                    "{personal_note}\n\n{sender_name}"
                ),
            ),
        }

    @classmethod
    def _normalizeSpec(
        cls,
        profile_id: str,
        raw: Mapping[str, Any],
        base: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Validate and normalize a custom or overridden profile descriptor."""
        clean_id = str(profile_id or "").strip().lower().replace("-", "_")
        if not clean_id or "/" in clean_id or ".." in clean_id:
            raise ValueError(f"Invalid campaign profile id: {profile_id!r}")
        seed = dict(base or {})
        raw_cat = str(
            raw.get("default_category")
            or seed.get("default_category")
            or "advisor"
        )
        raw_chans = (
            raw.get("preferred_channels")
            or seed.get("preferred_channels")
            or ["email"]
        )
        raw_forbid = (
            raw.get("forbidden_terms") or seed.get("forbidden_terms") or ()
        )
        raw_hooks = (
            raw.get("context_hooks") or seed.get("context_hooks") or ()
        )
        return {
            "id": clean_id,
            "title": str(
                raw.get("title") or seed.get("title") or clean_id
            ).strip(),
            "default_category": core.ProjectConfig.normalizeCategory(raw_cat),
            "preferred_channels": [
                str(c).strip().lower() for c in raw_chans if str(c).strip()
            ],
            "require_subject": bool(
                raw.get("require_subject", seed.get("require_subject", False))
            ),
            "supports_story_weaver": bool(
                raw.get(
                    "supports_story_weaver",
                    seed.get("supports_story_weaver", True),
                )
            ),
            "subject_template": str(
                raw.get("subject_template")
                or seed.get("subject_template")
                or "{topic}"
            ).strip(),
            "body_template": str(
                raw.get("body_template")
                or seed.get("body_template")
                or "{opening_line}"
            ).strip(),
            "forbidden_terms": [
                str(t).strip() for t in raw_forbid if str(t).strip()
            ],
            "context_hooks": [
                str(h).strip() for h in raw_hooks if str(h).strip()
            ],
        }

    def loadProfiles(self) -> Dict[str, Dict[str, Any]]:
        """Return merged built-in profiles and campaign_profiles overrides."""
        profiles = self.builtinProfiles()
        p = self.profilesPath
        if not p.is_file():
            return profiles
        loaded = json.loads(p.read_text(encoding="utf-8"))
        entries = (
            loaded.get("profiles", loaded) if isinstance(loaded, dict) else {}
        )
        if not isinstance(entries, dict):
            return profiles
        for pid, spec in entries.items():
            if not isinstance(spec, Mapping):
                continue
            clean_id = str(pid).strip().lower().replace("-", "_")
            profiles[clean_id] = self._normalizeSpec(
                clean_id, spec, base=profiles.get(clean_id)
            )
        return profiles

    def getProfile(self, profile_id: str) -> Dict[str, Any]:
        """Lookup a single campaign profile by slug or raise ValueError."""
        clean_id = str(profile_id or "").strip().lower().replace("-", "_")
        profiles = self.loadProfiles()
        if clean_id not in profiles:
            allowed = ", ".join(sorted(profiles))
            raise ValueError(
                f"Unknown campaign profile {profile_id!r}; "
                f"available: {allowed}"
            )
        return dict(profiles[clean_id])

    def saveProfile(self, profile_id: str, spec: Mapping[str, Any]) -> Path:
        """Validate and persist a project-scoped campaign profile override."""
        existing_custom: Dict[str, Any] = {}
        if self.profilesPath.is_file():
            raw = json.loads(self.profilesPath.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                existing_custom = dict(raw.get("profiles", raw))
        builtins = self.builtinProfiles()
        clean_id = str(profile_id or "").strip().lower().replace("-", "_")
        normalized = self._normalizeSpec(
            clean_id, spec, base=builtins.get(clean_id)
        )
        existing_custom[clean_id] = normalized
        writer = _commonCls(workspace, "AtomicFileWriter")
        writer.write_json_atomic(
            self.profilesPath, {"profiles": existing_custom}
        )
        return self.profilesPath

    def resolveHooks(self, raw_hooks: Sequence[str]) -> List[Dict[str, Any]]:
        """Resolve Story Weaver dossier context hooks inside workspace bounds."""
        base_paths = _commonCls(workspace, "BaseWorkspacePaths")
        project_root = self.paths.domain_data_dir.parent.resolve()
        ws_root = self.paths.projects_root.resolve()
        resolved_items: List[Dict[str, Any]] = []
        for raw_rel in raw_hooks or ():
            clean_rel = str(raw_rel or "").strip()
            if not clean_rel:
                continue
            proj_hit = base_paths.resolve_contained_path(
                project_root, clean_rel
            )
            ws_hit = base_paths.resolve_contained_path(
                ws_root, clean_rel
            )
            if proj_hit is None and ws_hit is None:
                raise ValueError(
                    "Unsafe or out-of-workspace dossier context hook "
                    f"rejected: {raw_rel!r}"
                )
            chosen = (
                proj_hit
                if (proj_hit is not None and proj_hit.is_file())
                else (ws_hit or proj_hit)
            )
            assert chosen is not None
            exists = chosen.is_file()
            excerpt = (
                chosen.read_text(encoding="utf-8")[:4096].strip()
                if exists
                else ""
            )
            resolved_items.append(
                {
                    "hook": clean_rel,
                    "rel_path": self.paths.format_rel(chosen),
                    "exists": exists,
                    "excerpt": excerpt,
                }
            )
        return resolved_items

    def validateOutbound(
        self,
        profile_id: str,
        contact: Mapping[str, Any],
        subject: str = "",
        body: str = "",
    ) -> Dict[str, Any]:
        """Sanitize prose and enforce strictest-union contact/profile OPSEC."""
        profile = self.getProfile(profile_id)
        clean_subj = self.renderer.sanitizeProse(str(subject or "")).strip()
        clean_body = self.renderer.sanitizeProse(str(body or "")).strip()
        if not clean_body:
            raise ValueError("Outbound message body cannot be empty.")
        if profile["require_subject"] and not clean_subj:
            raise ValueError(
                f"Campaign profile {profile['id']!r} requires a "
                "non-empty subject."
            )

        primary_cat = str(
            contact.get("primary_category")
            or profile["default_category"]
            or "advisor"
        )
        roles = list(contact.get("roles") or ())
        nda_signed = bool(contact.get("nda_signed", False))
        raw_tier = contact.get("opsec_tier")
        tier_int = (
            int(raw_tier)
            if isinstance(raw_tier, int) and not isinstance(raw_tier, bool)
            else None
        )
        extra_terms = [
            *(contact.get("forbidden_outbound_substrings") or ()),
            *(profile.get("forbidden_terms") or ()),
        ]
        policy = self.config.resolvePolicy(
            primary_category=primary_cat,
            roles=roles,
            nda_signed=nda_signed,
            explicit_opsec_tier=tier_int,
            extra_forbidden=extra_terms,
        )
        label = str(contact.get("key") or contact.get("name") or profile["id"])
        self.config.validateOutbound(
            subject=clean_subj,
            plain_body=clean_body,
            html_body=self.renderer.markdownToHtml(clean_body),
            context_label=label,
            override_forbidden=policy["forbidden_outbound_substrings"],
        )
        return {
            "profile_id": profile["id"],
            "subject": clean_subj,
            "body": clean_body,
            "opsec_tier": int(policy["opsec_tier"]),
            "forbidden_checked": list(policy["forbidden_outbound_substrings"]),
        }

    @staticmethod
    def _formatTemplate(template_str: str, values: Mapping[str, Any]) -> str:
        """Substitute format placeholders or raise ValueError on missing key."""
        formatter = string.Formatter()
        needed = {
            field_name
            for _, field_name, _, _ in formatter.parse(template_str)
            if field_name
        }
        missing = sorted(k for k in needed if k not in values)
        if missing:
            raise ValueError(
                f"Missing required template variable(s): {', '.join(missing)}"
            )
        return template_str.format(**values)

    def _buildDraftVars(
        self,
        profile: Mapping[str, Any],
        contact: Mapping[str, Any],
        variables: Optional[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        """Build default and caller-overridden draft template variables."""
        rcpt_name = str(
            contact.get("name") or contact.get("key") or "there"
        ).strip()
        first_tok = rcpt_name.split()[0] if rcpt_name else "there"
        sender = (
            self.config.signature_exact_matches[0]
            if self.config.signature_exact_matches
            else "Wade Holst"
        )
        merged: Dict[str, Any] = {
            "subject_prefix": self.config.subject_prefix,
            "project_title": self.config.report_title,
            "recipient_name": rcpt_name,
            "greeting": str(contact.get("greeting") or first_tok),
            "sender_name": sender,
            "topic": profile["title"],
            "opening_line": "Hope your week is going well.",
            "scope_summary": "",
            "thesis_summary": "",
            "event_title": self.config.report_title,
            "event_date": "TBD",
            "event_location": "TBD",
            "rsvp_prompt": "Please let us know if you can make it.",
            "personal_note": "",
        }
        if variables:
            for key, val in variables.items():
                merged[str(key)] = str(val)
        return merged

    def renderDraft(
        self,
        profile_id: str,
        contact: Mapping[str, Any],
        variables: Optional[Mapping[str, Any]] = None,
        extra_hooks: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """Hydrate a campaign profile draft with hooks and verify OPSEC."""
        profile = self.getProfile(profile_id)
        merged_vars = self._buildDraftVars(profile, contact, variables)
        raw_subj = self._formatTemplate(
            profile["subject_template"], merged_vars
        )
        raw_body = self._formatTemplate(profile["body_template"], merged_vars)
        validated = self.validateOutbound(
            profile["id"], contact, subject=raw_subj, body=raw_body
        )

        hook_inputs: List[str] = []
        if profile["supports_story_weaver"]:
            hook_inputs.extend(profile.get("context_hooks") or ())
            hook_inputs.extend(contact.get("dossier_files") or ())
            hook_inputs.extend(extra_hooks or ())
        validated["context_hooks"] = self.resolveHooks(
            list(dict.fromkeys(hook_inputs))
        )
        return validated

    # Backward-compatible snake_case aliases for CLI and switchboard callers.
    profiles_path = profilesPath
    builtin_profiles = builtinProfiles
    _normalize_profile_spec = _normalizeSpec
    load_profiles = loadProfiles
    get_profile = getProfile
    save_custom_profile = saveProfile
    resolve_context_hooks = resolveHooks
    validate_and_sanitize_outbound = validateOutbound
    _format_template = _formatTemplate
    render_campaign_draft = renderDraft
