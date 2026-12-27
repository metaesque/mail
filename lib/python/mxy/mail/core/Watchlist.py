"""Per-campaign sender, domain, and thread watchlist store and matcher."""

from datetime import datetime, timezone
from email.utils import getaddresses
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .Paths import Paths
from .ProjectConfig import ProjectConfig


class Watchlist:
    """Manages merged campaign watchlists, freemail guards, and matching."""

    SCHEMA_VERSION = 1

    FREEMAIL_DOMAINS: frozenset = frozenset(
        {
            "gmail.com",
            "googlemail.com",
            "yahoo.com",
            "yahoo.ca",
            "yahoo.co.uk",
            "outlook.com",
            "hotmail.com",
            "hotmail.ca",
            "live.com",
            "msn.com",
            "icloud.com",
            "me.com",
            "mac.com",
            "proton.me",
            "protonmail.com",
            "aol.com",
            "gmx.com",
            "mail.com",
            "yandex.com",
        }
    )

    _EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
    _DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?)+$")
    _MSGID_ANGLE_RE = re.compile(r"<([^<>\s]+@[^<>\s]+)>")
    _SUBJ_PREFIX_RE = re.compile(r"^(?:\s*(?:re|fwd|fw)\s*:\s*)+", re.IGNORECASE)

    def __init__(
        self,
        paths: Paths,
        config: Optional[ProjectConfig] = None,
        clock_fn: Optional[Callable[[], datetime]] = None,
    ) -> None:
        """Bind campaign paths, project configuration, and optional clock."""
        self.paths = paths
        self.config = config or ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self._clock = clock_fn or (lambda: datetime.now(timezone.utc))

    @classmethod
    def isFreemailDomain(cls, domain: str) -> bool:
        """Return True when domain is or sits under a consumer freemail host."""
        clean = cls._cleanDomain(domain, allow_empty=True)
        if not clean:
            return False
        if clean in cls.FREEMAIL_DOMAINS:
            return True
        return any(clean.endswith(f".{fm}") for fm in cls.FREEMAIL_DOMAINS)

    @classmethod
    def _cleanEmail(cls, raw: Any) -> str:
        """Normalize an email address string or raise ValueError if malformed."""
        text = str(raw or "").strip()
        if not text:
            return ""
        parsed = getaddresses([text])
        cand = parsed[0][1].strip().lower() if parsed and parsed[0][1] else text.lower()
        if not cls._EMAIL_RE.fullmatch(cand):
            raise ValueError(f"Invalid email address in watchlist rule: {raw!r}")
        return cand

    @classmethod
    def _cleanDomain(cls, raw: Any, allow_empty: bool = False) -> str:
        """Normalize a domain token, stripping leading @ or wildcard prefix."""
        text = str(raw or "").strip().lower()
        if not text:
            return ""
        if "@" in text:
            text = text.rsplit("@", 1)[-1].strip()
        if text.startswith("*."):
            text = text[2:]
        text = text.strip(".")
        if not text and allow_empty:
            return ""
        if not cls._DOMAIN_RE.fullmatch(text):
            if allow_empty:
                return ""
            raise ValueError(f"Invalid domain in watchlist rule: {raw!r}")
        return text

    @classmethod
    def _cleanMessageId(cls, raw: Any) -> str:
        """Normalize an RFC 822 Message-ID by stripping angle brackets."""
        text = str(raw or "").strip()
        if not text:
            return ""
        m = cls._MSGID_ANGLE_RE.search(text)
        token = m.group(1) if m else text.strip("<>").strip()
        if not token or any(ch.isspace() for ch in token):
            raise ValueError(f"Invalid Message-ID in watchlist rule: {raw!r}")
        return token

    @classmethod
    def _normSubject(cls, raw: Any) -> str:
        """Strip Re:/Fwd: prefixes and collapse whitespace for subject match."""
        text = str(raw or "").strip()
        if not text:
            return ""
        stripped = cls._SUBJ_PREFIX_RE.sub("", text)
        return " ".join(stripped.split()).lower()

    @classmethod
    def _cleanLabel(cls, raw: Any) -> str:
        """Normalize a Gmail label name by trimming quotes and whitespace."""
        text = str(raw or "").strip().strip('"').strip("'")
        return text.lstrip("\\").strip()

    @classmethod
    def _ruleSignature(cls, rule: Mapping[str, Any]) -> Tuple[str, ...]:
        """Build canonical deduplication tuple across rule match dimensions."""
        return (
            str(rule.get("email") or "").lower(),
            str(rule.get("domain") or "").lower(),
            cls._normSubject(rule.get("subject") or ""),
            str(rule.get("message_id") or "").lower(),
            str(rule.get("label") or "").lower(),
            str(rule.get("target_key") or "").strip(),
        )

    @classmethod
    def _ruleId(cls, rule: Mapping[str, Any], prefix: str = "wl") -> str:
        """Generate deterministic compact rule identifier from canonical fields."""
        sig = "|".join(cls._ruleSignature(rule))
        digest = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:10]
        return f"{prefix}_{digest}"

    @classmethod
    def validateRule(
        cls, raw_rule: Mapping[str, Any], source: str = "watchlist"
    ) -> Dict[str, Any]:
        """Normalize a rule and reject bare freemail domain wildcards."""
        if not isinstance(raw_rule, Mapping):
            raise ValueError("Watchlist rule must be a mapping")
        email_val = cls._cleanEmail(raw_rule.get("email"))
        domain_val = cls._cleanDomain(raw_rule.get("domain"))
        subject_val = " ".join(str(raw_rule.get("subject") or "").split())
        msgid_val = cls._cleanMessageId(raw_rule.get("message_id"))
        raw_lbl = raw_rule.get("label")
        if not raw_lbl:
            raw_lbl = raw_rule.get("gmail_label")
        label_val = cls._cleanLabel(raw_lbl)
        if not any((email_val, domain_val, subject_val, msgid_val, label_val)):
            raise ValueError(
                "Watchlist rule requires at least one of: email, domain, "
                "subject, message_id, or label."
            )
        scoped = bool(email_val or msgid_val or subject_val or label_val)
        if domain_val and cls.isFreemailDomain(domain_val) and not scoped:
            raise ValueError(
                f"Blocked freemail domain wildcard {domain_val!r}: scope with "
                "an exact email, message_id, subject, or Gmail label."
            )
        target_key = str(raw_rule.get("target_key") or "").strip()
        note = " ".join(str(raw_rule.get("note") or "").split())
        enabled = bool(raw_rule.get("enabled", True))
        norm: Dict[str, Any] = {
            "id": str(raw_rule.get("id") or "").strip(),
            "enabled": enabled,
            "source": str(source or "watchlist").strip() or "watchlist",
        }
        if email_val:
            norm["email"] = email_val
        if domain_val:
            norm["domain"] = domain_val
        if subject_val:
            norm["subject"] = subject_val
        if msgid_val:
            norm["message_id"] = msgid_val
        if label_val:
            norm["label"] = label_val
        if target_key:
            norm["target_key"] = target_key
        if note:
            norm["note"] = note
        if not norm["id"]:
            pfx = "cfg" if norm["source"] == "config" else "wl"
            norm["id"] = cls._ruleId(norm, prefix=pfx)
        return norm

    def loadFile(self) -> Dict[str, Any]:
        """Load mutable project/data/mail/watchlist.json or empty baseline."""
        path = self.paths.watchlistPath
        if not path.is_file():
            return {
                "schema_version": self.SCHEMA_VERSION,
                "updated_at": "",
                "rules": [],
            }
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Watchlist file must be a JSON object: {path}")
        raw_rules = raw.get("rules")
        if raw_rules is None:
            raw_rules = []
        if not isinstance(raw_rules, list):
            raise ValueError(f"Watchlist rules must be a JSON array: {path}")
        rules = [self.validateRule(r, source="watchlist") for r in raw_rules]
        return {
            "schema_version": int(raw.get("schema_version") or self.SCHEMA_VERSION),
            "updated_at": str(raw.get("updated_at") or ""),
            "rules": rules,
        }

    def _configRules(self) -> List[Dict[str, Any]]:
        """Expand declarative rfq_config.json watchlist section into rules."""
        cfg_wl = getattr(self.config, "watchlist", None)
        if not isinstance(cfg_wl, Mapping) or not cfg_wl:
            return []
        out: List[Dict[str, Any]] = []
        for entry in cfg_wl.get("rules") or ():
            if isinstance(entry, Mapping):
                out.append(self.validateRule(entry, source="config"))
        key_map = (
            ("emails", "email"),
            ("domains", "domain"),
            ("subjects", "subject"),
            ("message_ids", "message_id"),
            ("gmail_labels", "label"),
            ("labels", "label"),
        )
        for seq_key, field_name in key_map:
            for item in cfg_wl.get(seq_key) or ():
                val = str(item or "").strip()
                if val:
                    out.append(self.validateRule({field_name: val}, source="config"))
        return out

    def loadMerged(self) -> List[Dict[str, Any]]:
        """Merge read-only rfq_config.json rules with mutable watchlist.json."""
        merged: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, ...]] = set()
        for rule in self._configRules() + self.loadFile()["rules"]:
            sig = self._ruleSignature(rule)
            if sig in seen:
                continue
            seen.add(sig)
            merged.append(rule)
        return merged

    def _saveAtomic(self, rules: Sequence[Mapping[str, Any]]) -> Path:
        """Atomically persist campaign watchlist.json via a sibling .tmp file."""
        path = self.paths.watchlistPath
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = self._clock().strftime("%Y-%m-%dT%H:%M:%SZ")
        clean_rules: List[Dict[str, Any]] = []
        for rule in rules:
            copy = dict(rule)
            copy.pop("source", None)
            clean_rules.append(copy)
        payload = {
            "schema_version": self.SCHEMA_VERSION,
            "updated_at": stamp,
            "rules": clean_rules,
        }
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, indent=2, sort_keys=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, path)
        return path

    def addRule(
        self,
        email: str = "",
        domain: str = "",
        subject: str = "",
        message_id: str = "",
        label: str = "",
        target_key: str = "",
        note: str = "",
        rule_id: str = "",
        enabled: bool = True,
    ) -> Dict[str, Any]:
        """Validate and upsert a rule into project/data/mail/watchlist.json."""
        rule = self.validateRule(
            {
                "id": rule_id,
                "email": email,
                "domain": domain,
                "subject": subject,
                "message_id": message_id,
                "label": label,
                "target_key": target_key,
                "note": note,
                "enabled": enabled,
            },
            source="watchlist",
        )
        doc = self.loadFile()
        rules = list(doc["rules"])
        sig = self._ruleSignature(rule)
        replaced = False
        for idx, existing in enumerate(rules):
            if existing["id"] == rule["id"] or self._ruleSignature(existing) == sig:
                rules[idx] = rule
                replaced = True
                break
        if not replaced:
            rules.append(rule)
        self._saveAtomic(rules)
        return rule

    def removeRule(
        self,
        rule_id: str = "",
        email: str = "",
        domain: str = "",
        subject: str = "",
        message_id: str = "",
        label: str = "",
    ) -> List[Dict[str, Any]]:
        """Remove matching rules from watchlist.json without touching config."""
        rid = str(rule_id or "").strip()
        c_email = self._cleanEmail(email) if email else ""
        c_dom = self._cleanDomain(domain, allow_empty=True) if domain else ""
        c_subj = self._normSubject(subject) if subject else ""
        c_mid = self._cleanMessageId(message_id).lower() if message_id else ""
        c_lbl = self._cleanLabel(label).lower() if label else ""
        if not any((rid, c_email, c_dom, c_subj, c_mid, c_lbl)):
            raise ValueError("Specify --id or at least one matcher field to remove.")

        def _hit(rule: Mapping[str, Any]) -> bool:
            if rid and str(rule.get("id") or "") != rid:
                return False
            if c_email and str(rule.get("email") or "").lower() != c_email:
                return False
            if c_dom and str(rule.get("domain") or "").lower() != c_dom:
                return False
            if c_subj and self._normSubject(rule.get("subject") or "") != c_subj:
                return False
            if c_mid and str(rule.get("message_id") or "").lower() != c_mid:
                return False
            if c_lbl and str(rule.get("label") or "").lower() != c_lbl:
                return False
            return True

        doc = self.loadFile()
        kept: List[Dict[str, Any]] = []
        removed: List[Dict[str, Any]] = []
        for rule in doc["rules"]:
            (removed if _hit(rule) else kept).append(rule)
        if removed:
            self._saveAtomic(kept)
            return removed
        cfg_hits = [r for r in self._configRules() if _hit(r)]
        if cfg_hits:
            raise ValueError(
                "Matched read-only rule(s) from rfq_config.json; edit "
                "rfq_config.json directly rather than watchlist remove."
            )
        return []

    @classmethod
    def _extractAddrs(cls, entry: Mapping[str, Any]) -> Set[str]:
        """Extract lowercase participant email addresses from message headers."""
        addrs: Set[str] = set()
        for key in ("from", "to", "cc", "reply_to", "sender", "participants"):
            val = entry.get(key)
            if not val:
                continue
            raw_list = [val] if isinstance(val, str) else list(val)
            for chunk in raw_list:
                for _, addr in getaddresses([str(chunk)]):
                    low = addr.strip().lower()
                    if "@" in low:
                        addrs.add(low)
                for found in cls._EMAIL_RE.findall(str(chunk)):
                    addrs.add(found.lower())
        return addrs

    @classmethod
    def _extractMsgIds(cls, entry: Mapping[str, Any]) -> Set[str]:
        """Extract normalized Message-ID tokens across reply/reference headers."""
        ids: Set[str] = set()
        for key in ("message_id", "in_reply_to", "references", "msg_id"):
            val = entry.get(key)
            if not val:
                continue
            chunks = [val] if isinstance(val, str) else list(val)
            for chunk in chunks:
                text = str(chunk or "").strip()
                if not text:
                    continue
                angled = cls._MSGID_ANGLE_RE.findall(text)
                if angled:
                    ids.update(tok.lower() for tok in angled)
                else:
                    for part in text.split():
                        clean = part.strip("<>").strip().lower()
                        if "@" in clean:
                            ids.add(clean)
        return ids

    @classmethod
    def _extractLabels(cls, entry: Mapping[str, Any]) -> Set[str]:
        """Extract normalized lowercase Gmail labels from an entry dict."""
        labels: Set[str] = set()
        for key in ("labels", "gm_labels", "x_gm_labels"):
            val = entry.get(key)
            if not val:
                continue
            items = [x.strip() for x in val.split(",")] if isinstance(val, str) else list(val)
            for item in items:
                clean = cls._cleanLabel(item).lower()
                if clean:
                    labels.add(clean)
        return labels

    @classmethod
    def _ruleMatches(
        cls,
        rule: Mapping[str, Any],
        addrs: Set[str],
        domains: Set[str],
        norm_subj: str,
        msg_ids: Set[str],
        labels: Set[str],
    ) -> bool:
        """Evaluate compound rule match fields as logical AND."""
        if not rule.get("enabled", True):
            return False
        r_email = str(rule.get("email") or "").lower()
        r_dom = str(rule.get("domain") or "").lower()
        r_subj = cls._normSubject(rule.get("subject") or "")
        r_mid = str(rule.get("message_id") or "").lower()
        r_lbl = str(rule.get("label") or "").lower()
        if not any((r_email, r_dom, r_subj, r_mid, r_lbl)):
            return False
        if r_dom and cls.isFreemailDomain(r_dom) and not any((r_email, r_subj, r_mid, r_lbl)):
            return False
        if r_email and r_email not in addrs:
            return False
        if r_dom and not any(d == r_dom or d.endswith(f".{r_dom}") for d in domains):
            return False
        if r_subj and r_subj not in norm_subj:
            return False
        if r_mid and r_mid not in msg_ids:
            return False
        if r_lbl and r_lbl not in labels:
            return False
        return True

    def matchesEntry(
        self,
        entry: Mapping[str, Any],
        target_key: Optional[str] = None,
        include_unscoped: bool = True,
        rules: Optional[Sequence[Mapping[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Return merged enabled rules matching an email or IMAP header dict."""
        active = list(rules) if rules is not None else self.loadMerged()
        addrs = self._extractAddrs(entry)
        domains = {a.rsplit("@", 1)[-1] for a in addrs if "@" in a}
        norm_subj = self._normSubject(entry.get("subject") or "")
        msg_ids = self._extractMsgIds(entry)
        labels = self._extractLabels(entry)
        hits: List[Dict[str, Any]] = []
        for rule in active:
            r_target = str(rule.get("target_key") or "").strip()
            if target_key is not None:
                if r_target and r_target != target_key:
                    continue
                if not r_target and not include_unscoped:
                    continue
            if self._ruleMatches(rule, addrs, domains, norm_subj, msg_ids, labels):
                hits.append(dict(rule))
        return hits

    @staticmethod
    def _escapeRaw(text: str) -> str:
        """Escape backslashes and double quotes for Gmail X-GM-RAW tokens."""
        return str(text or "").replace("\\", "\\\\").replace('"', '\\"')

    def buildRawTerms(
        self, rules: Optional[Sequence[Mapping[str, Any]]] = None
    ) -> List[str]:
        """Compile enabled rules into safe, deduplicated X-GM-RAW clauses."""
        active = list(rules) if rules is not None else self.loadMerged()
        terms: List[str] = []
        seen: Set[str] = set()
        for rule in active:
            if not rule.get("enabled", True):
                continue
            parts: List[str] = []
            r_email = str(rule.get("email") or "").strip().lower()
            r_dom = str(rule.get("domain") or "").strip().lower()
            r_subj = " ".join(str(rule.get("subject") or "").split())
            r_mid = self._cleanMessageId(rule.get("message_id") or "")
            r_lbl = self._cleanLabel(rule.get("label") or "")
            if r_email:
                parts.append(f"(from:{r_email} OR to:{r_email})")
            if r_dom and not self.isFreemailDomain(r_dom):
                parts.append(f"(from:@{r_dom} OR to:@{r_dom})")
            if r_subj:
                parts.append(f'subject:"{self._escapeRaw(r_subj)}"')
            if r_mid:
                parts.append(f"rfc822msgid:{r_mid}")
            if r_lbl:
                parts.append(f'label:"{self._escapeRaw(r_lbl)}"')
            if not parts:
                continue
            clause = " ".join(parts) if len(parts) == 1 else f"({' '.join(parts)})"
            if clause not in seen:
                seen.add(clause)
                terms.append(clause)
        return terms

    @classmethod
    def _recordSignals(
        cls, rec: Mapping[str, Any], self_addrs: Set[str]
    ) -> Tuple[str, List[str], List[str]]:
        """Extract target key, external emails, and corporate domains from rec."""
        r_key = str(rec.get("key") or rec.get("rfq_key") or "").strip()
        raw_addrs = {
            "to": [
                rec.get("all_known_emails") or [],
                rec.get("configured_emails") or [],
                rec.get("emails") or [],
                rec.get("email") or "",
                rec.get("to") or "",
            ]
        }
        addrs = sorted(cls._extractAddrs(raw_addrs) - self_addrs)
        doms: List[str] = []
        for raw_dom in rec.get("vendor_domains") or ():
            clean_dom = cls._cleanDomain(raw_dom, allow_empty=True)
            if clean_dom and clean_dom not in doms:
                doms.append(clean_dom)
        return r_key, addrs, doms

    def suggestRules(
        self,
        state: Optional[Mapping[str, Any]] = None,
        uid_cache: Optional[Mapping[str, Any]] = None,
        records: Sequence[Mapping[str, Any]] = (),
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Propose unseen watchlist rules offline from state, cache, and records."""
        max_items = max(1, int(limit))
        self_addrs = self.config.selfAddresses()
        self_doms = {a.rsplit("@", 1)[-1] for a in self_addrs if "@" in a}
        proposals: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, ...]] = {self._ruleSignature(r) for r in self.loadMerged()}

        def _add(raw_rule: Dict[str, Any], reason: str) -> None:
            if len(proposals) >= max_items:
                return
            try:
                norm = self.validateRule(raw_rule, source="suggested")
            except ValueError:
                return
            sig = self._ruleSignature(norm)
            if sig in seen:
                return
            seen.add(sig)
            norm["reason"] = reason
            proposals.append(norm)

        cfg_lbl = self._cleanLabel(self.config.gmail_label)
        if cfg_lbl:
            _add({"label": cfg_lbl}, "Campaign Gmail label from rfq_config.json")

        threads = (state or {}).get("threads") or {}
        uid_msgs = (uid_cache or {}).get("uids") or (uid_cache or {}).get("messages") or {}
        if isinstance(threads, Mapping):
            for t_key, t_st in sorted(threads.items()):
                msgs = t_st.get("messages") if isinstance(t_st, Mapping) else None
                if not isinstance(msgs, Mapping):
                    continue
                for uid_str, m_meta in sorted(msgs.items()):
                    if not isinstance(m_meta, Mapping):
                        continue
                    cached = uid_msgs.get(str(uid_str)) if isinstance(uid_msgs, Mapping) else None
                    merged_msg = dict(cached) if isinstance(cached, Mapping) else {}
                    merged_msg.update(m_meta)
                    for lbl in sorted(self._extractLabels(merged_msg)):
                        _add({"label": lbl, "target_key": str(t_key)}, f"Observed label on {t_key}")
                    for addr in sorted(self._extractAddrs(merged_msg) - self_addrs):
                        dom = addr.rsplit("@", 1)[-1]
                        if self.isFreemailDomain(dom):
                            _add({"email": addr, "target_key": str(t_key)}, f"Freemail contact on {t_key}")
                        elif dom not in self_doms:
                            _add({"domain": dom, "target_key": str(t_key)}, f"Corporate domain on {t_key}")
                    mid = self._cleanMessageId(merged_msg.get("message_id") or "")
                    if mid and str(merged_msg.get("direction") or "") not in ("WADE_OUTBOUND", "BOUNCE_DSN"):
                        _add({"message_id": mid, "target_key": str(t_key)}, f"Active thread anchor on {t_key}")

        for rec in records or ():
            if not isinstance(rec, Mapping):
                continue
            r_key, addrs, doms = self._recordSignals(rec, self_addrs)
            for dom in doms:
                if not self.isFreemailDomain(dom) and dom not in self_doms:
                    _add({"domain": dom, "target_key": r_key}, f"Configured vendor domain for {r_key}")
            for addr in addrs:
                dom = addr.rsplit("@", 1)[-1]
                if self.isFreemailDomain(dom):
                    _add({"email": addr, "target_key": r_key}, f"Configured freemail contact for {r_key}")
                elif dom not in self_doms:
                    _add({"domain": dom, "target_key": r_key}, f"Configured vendor domain for {r_key}")
        return proposals[:max_items]
