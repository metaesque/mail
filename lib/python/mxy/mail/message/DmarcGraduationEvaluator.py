"""Multi-day DMARC graduation verifier and app-mail subdomain isolation check."""

import datetime
import re
from typing import (
    Any,
    ClassVar,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from mxy.mail import core  # IdentityPolicy, ProjectConfig


class DmarcGraduationEvaluator:
    """Evaluates DMARC RUA readiness for p=quarantine/reject and subdomain split."""

    DEFAULT_MIN_DAYS: ClassVar[int] = 14
    DEFAULT_MIN_PASS_PCT: ClassVar[float] = 100.0
    DEFAULT_TARGET_POLICY: ClassVar[str] = "quarantine"
    VALID_TARGET_POLICIES: ClassVar[Tuple[str, ...]] = ("quarantine", "reject")
    DEFAULT_MAIL_SUBDOMAIN: ClassVar[str] = "mail"
    DEFAULT_SPF_INCLUDE: ClassVar[str] = "_spf.google.com"
    DEFAULT_RUA_LOCAL: ClassVar[str] = "dmarc"
    MAX_TABLE_WIDTH: ClassVar[int] = 80
    _LABEL_RE: ClassVar[re.Pattern[str]] = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
    _FIRST_PARTY_INFRA: ClassVar[Tuple[str, ...]] = (
        "google.com",
        "googlemail.com",
        "_spf.google.com",
    )

    @staticmethod
    def _normDomain(raw: Any) -> str:
        """Normalize a domain string to lowercase stripped without trailing dot."""
        return str(raw or "").strip().lower().rstrip(".")

    @classmethod
    def _normSubdomain(cls, raw_sub: str) -> str:
        """Validate and normalize a DNS subdomain label such as mail."""
        clean = str(raw_sub or cls.DEFAULT_MAIL_SUBDOMAIN).strip().lower().strip(".")
        if not clean or not all(cls._LABEL_RE.match(p) for p in clean.split(".")):
            raise ValueError(f"Invalid mail subdomain label: {raw_sub!r}")
        return clean

    @staticmethod
    def _parseEpoch(raw: Any) -> Optional[int]:
        """Parse positive Unix epoch seconds from a RUA date_range field."""
        text = str(raw or "").strip()
        if not text:
            return None
        try:
            val = int(float(text))
        except ValueError:
            return None
        return val if val > 0 else None

    @classmethod
    def computeSpan(cls, reports: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Compute observation span days and distinct UTC dates from RUA reports."""
        begins: List[int] = []
        ends: List[int] = []
        utc_days: Set[str] = set()
        for rep in reports:
            b_ts = cls._parseEpoch(rep.get("begin"))
            e_ts = cls._parseEpoch(rep.get("end"))
            if b_ts is not None:
                begins.append(b_ts)
            if e_ts is not None:
                ends.append(e_ts)
            if b_ts is not None and e_ts is not None and e_ts >= b_ts:
                cur = datetime.datetime.fromtimestamp(
                    b_ts, tz=datetime.timezone.utc
                ).date()
                last_dt = datetime.datetime.fromtimestamp(
                    max(e_ts - 1, b_ts), tz=datetime.timezone.utc
                ).date()
                while cur <= last_dt and len(utc_days) < 3660:
                    utc_days.add(cur.isoformat())
                    cur += datetime.timedelta(days=1)
        if not begins or not ends:
            return {
                "earliest_ts": 0,
                "latest_ts": 0,
                "span_days": 0.0,
                "distinct_days": 0,
                "start_date": "",
                "end_date": "",
            }
        lo, hi = min(begins), max(ends)
        span_days = round(max(hi - lo, 0) / 86400.0, 2)
        start_d = datetime.datetime.fromtimestamp(lo, tz=datetime.timezone.utc).date()
        end_d = datetime.datetime.fromtimestamp(hi, tz=datetime.timezone.utc).date()
        return {
            "earliest_ts": lo,
            "latest_ts": hi,
            "span_days": span_days,
            "distinct_days": len(utc_days),
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
        }

    @classmethod
    def recommendedDns(
        cls,
        domain: str,
        target_policy: str = DEFAULT_TARGET_POLICY,
        mail_subdomain: str = DEFAULT_MAIL_SUBDOMAIN,
        rua_email: str = "",
        spf_include: str = DEFAULT_SPF_INCLUDE,
    ) -> Dict[str, Any]:
        """Build exact DNS TXT upgrade records for DMARC, SPF -all, and mail sub."""
        dom = cls._normDomain(domain)
        if not dom or "." not in dom:
            raise ValueError(f"Valid target domain required, got {domain!r}")
        pol = str(target_policy or cls.DEFAULT_TARGET_POLICY).strip().lower()
        if pol not in cls.VALID_TARGET_POLICIES:
            raise ValueError(
                f"target_policy must be one of {cls.VALID_TARGET_POLICIES}, got {pol!r}"
            )
        sub_lbl = cls._normSubdomain(mail_subdomain)
        sub_fqdn = f"{sub_lbl}.{dom}"
        rua = str(rua_email or "").strip().lower() or f"{cls.DEFAULT_RUA_LOCAL}@{dom}"
        spf_inc = str(spf_include or cls.DEFAULT_SPF_INCLUDE).strip()

        q_val = (
            f"v=DMARC1; p=quarantine; sp=quarantine; adkim=r; aspf=r; "
            f"pct=100; rua=mailto:{rua}"
        )
        r_val = (
            f"v=DMARC1; p=reject; sp=reject; adkim=r; aspf=r; "
            f"pct=100; rua=mailto:{rua}"
        )
        spf_val = f"v=spf1 include:{spf_inc} -all"
        sub_spf_val = "v=spf1 ~all"
        sub_dmarc_val = (
            f"v=DMARC1; p={pol}; adkim=r; aspf=r; pct=100; rua=mailto:{rua}"
        )
        target_val = r_val if pol == "reject" else q_val
        records = {
            "dmarc_target": f'_dmarc.{dom} TXT "{target_val}"',
            "dmarc_quarantine": f'_dmarc.{dom} TXT "{q_val}"',
            "dmarc_reject": f'_dmarc.{dom} TXT "{r_val}"',
            "spf_strict": f'{dom} TXT "{spf_val}"',
            "mail_subdomain_spf": f'{sub_fqdn} TXT "{sub_spf_val}"',
            "mail_subdomain_dmarc": f'_dmarc.{sub_fqdn} TXT "{sub_dmarc_val}"',
        }
        return {
            "domain": dom,
            "target_policy": pol,
            "mail_subdomain": sub_fqdn,
            "rua_email": rua,
            "records": records,
            "lines": [
                records["dmarc_target"],
                records["spf_strict"],
                records["mail_subdomain_spf"],
                records["mail_subdomain_dmarc"],
            ],
        }

    @classmethod
    def _isAlignedDomain(
        cls, candidate: str, apex: str, policy: core.IdentityPolicy
    ) -> bool:
        """Return True when candidate belongs to apex, first-party, or core infra."""
        clean = cls._normDomain(candidate)
        if not clean:
            return True
        if clean == apex or clean.endswith(f".{apex}"):
            return True
        if policy.isFirstPartyDomain(clean):
            return True
        return any(
            clean == inf or clean.endswith(f".{inf}")
            for inf in cls._FIRST_PARTY_INFRA
        )

    @classmethod
    def checkSubdomainIsolation(
        cls,
        domain: str,
        records: Sequence[Mapping[str, Any]],
        mail_subdomain: str = DEFAULT_MAIL_SUBDOMAIN,
        policy: Optional[core.IdentityPolicy] = None,
    ) -> Dict[str, Any]:
        """Inspect RUA records for third-party or failing app mail on the apex."""
        apex = cls._normDomain(domain)
        sub_lbl = cls._normSubdomain(mail_subdomain)
        sub_fqdn = f"{sub_lbl}.{apex}"
        id_pol = policy or core.IdentityPolicy.fromConfig(None)
        sub_msgs = 0
        apex_unisolated = 0
        mixed_senders: Set[str] = set()
        observed_subs: Set[str] = set()

        for rec in records:
            cnt = max(int(rec.get("count") or 0), 0)
            hdr_from = cls._normDomain(rec.get("header_from") or apex)
            env_from = cls._normDomain(rec.get("envelope_from") or "")
            if hdr_from.endswith(f".{apex}"):
                observed_subs.add(hdr_from)
            if hdr_from == sub_fqdn or env_from == sub_fqdn:
                sub_msgs += cnt
                continue
            if hdr_from != apex:
                continue
            ext_domains: Set[str] = set()
            if env_from and not cls._isAlignedDomain(env_from, apex, id_pol):
                ext_domains.add(env_from)
            for auth_key in ("spf_auth", "dkim_auth"):
                for entry in rec.get(auth_key) or ():
                    adom = cls._normDomain(entry.get("domain") or "")
                    if adom and not cls._isAlignedDomain(adom, apex, id_pol):
                        ext_domains.add(adom)
            if ext_domains and not bool(rec.get("dmarc_pass")):
                apex_unisolated += cnt
                mixed_senders.update(ext_domains)
            elif ext_domains and (
                not bool(rec.get("spf_aligned")) or not bool(rec.get("dkim_aligned"))
            ):
                apex_unisolated += cnt
                mixed_senders.update(ext_domains)

        blockers: List[str] = []
        if apex_unisolated > 0:
            senders_s = ", ".join(sorted(mixed_senders))
            blockers.append(
                f"Apex {apex} has {apex_unisolated} message(s) via unisolated "
                f"external sender(s) ({senders_s}); isolate onto {sub_fqdn}."
            )
        return {
            "subdomain_fqdn": sub_fqdn,
            "isolated": apex_unisolated == 0,
            "subdomain_messages": sub_msgs,
            "apex_unisolated_messages": apex_unisolated,
            "apex_mixed_senders": sorted(mixed_senders),
            "observed_subdomains": sorted(observed_subs),
            "blockers": blockers,
        }

    @classmethod
    def _evaluateDomain(
        cls,
        dom: str,
        dom_reports: Sequence[Mapping[str, Any]],
        policy: core.IdentityPolicy,
        min_days: int,
        min_pass_pct: float,
        target_policy: str,
        mail_subdomain: str,
    ) -> Dict[str, Any]:
        """Evaluate graduation readiness gates for one normalized domain."""
        span = cls.computeSpan(dom_reports)
        records: List[Mapping[str, Any]] = []
        cur_p = "none"
        for rep in dom_reports:
            pol_d = rep.get("policy") or {}
            if pol_d.get("p"):
                cur_p = str(pol_d["p"]).strip().lower()
            records.extend(rep.get("records") or ())

        tot = sum(max(int(r.get("count") or 0), 0) for r in records)
        d_pass = sum(max(int(r.get("count") or 0), 0) for r in records if r.get("dmarc_pass"))
        s_pass = sum(max(int(r.get("count") or 0), 0) for r in records if r.get("spf_aligned"))
        k_pass = sum(max(int(r.get("count") or 0), 0) for r in records if r.get("dkim_aligned"))
        pass_pct = round((d_pass * 100.0 / tot), 2) if tot > 0 else 0.0
        iso = cls.checkSubdomainIsolation(
            dom, records, mail_subdomain=mail_subdomain, policy=policy
        )

        blockers: List[str] = []
        if not dom_reports or tot <= 0:
            blockers.append(f"No RUA messages observed for {dom}.")
        if span["span_days"] < float(min_days):
            blockers.append(
                f"Observation span {span['span_days']:.2f}d is below "
                f"minimum {min_days}d."
            )
        if tot > 0 and pass_pct < float(min_pass_pct):
            blockers.append(
                f"First-party DMARC pass rate {pass_pct:.2f}% is below "
                f"threshold {min_pass_pct:.2f}% ({tot - d_pass} failed)."
            )
        blockers.extend(iso["blockers"])
        ready = len(blockers) == 0
        rec_dns = (
            cls.recommendedDns(
                dom, target_policy=target_policy, mail_subdomain=mail_subdomain
            )
            if ready
            else None
        )
        return {
            "domain": dom,
            "first_party": policy.isFirstPartyDomain(dom),
            "current_policy": cur_p,
            "target_policy": target_policy,
            "reports": len(dom_reports),
            "span": span,
            "messages": tot,
            "dmarc_pass": d_pass,
            "spf_aligned": s_pass,
            "dkim_aligned": k_pass,
            "fail_count": tot - d_pass,
            "pass_pct": pass_pct,
            "subdomain_isolation": iso,
            "ready": ready,
            "status": "READY" if ready else "BLOCKED",
            "blockers": blockers,
            "recommended_dns": rec_dns,
        }

    @classmethod
    def evaluate(
        cls,
        reports: Sequence[Mapping[str, Any]],
        domains: Sequence[str] = (),
        config: Optional[core.ProjectConfig] = None,
        min_days: int = DEFAULT_MIN_DAYS,
        min_pass_pct: float = DEFAULT_MIN_PASS_PCT,
        target_policy: str = DEFAULT_TARGET_POLICY,
        mail_subdomain: str = DEFAULT_MAIL_SUBDOMAIN,
    ) -> Dict[str, Any]:
        """Evaluate multi-day RUA reports for DMARC and subdomain graduation."""
        pol_target = str(target_policy or cls.DEFAULT_TARGET_POLICY).strip().lower()
        if pol_target not in cls.VALID_TARGET_POLICIES:
            raise ValueError(
                f"target_policy must be one of {cls.VALID_TARGET_POLICIES}, got {pol_target!r}"
            )
        sub_lbl = cls._normSubdomain(mail_subdomain)
        eff_min_days = max(int(min_days), 1)
        eff_min_pct = max(min(float(min_pass_pct), 100.0), 0.0)
        policy = core.IdentityPolicy.fromConfig(config)

        req_doms = sorted({cls._normDomain(d) for d in domains if cls._normDomain(d)})
        seen_keys: Set[Tuple[str, str, str]] = set()
        by_dom: Dict[str, List[Mapping[str, Any]]] = {}
        dup_cnt, kept_cnt = 0, 0
        for rep in reports:
            dom = cls._normDomain((rep.get("policy") or {}).get("domain"))
            if not dom or (req_doms and dom not in req_doms):
                continue
            r_id = str(rep.get("report_id") or "").strip()
            d_key = (str(rep.get("org_name") or "").strip().lower(), r_id, dom)
            if r_id and d_key in seen_keys:
                dup_cnt += 1
                continue
            seen_keys.add(d_key)
            kept_cnt += 1
            by_dom.setdefault(dom, []).append(rep)

        eval_doms = req_doms or sorted(by_dom.keys()) or list(policy.allDomains())
        results = [
            cls._evaluateDomain(
                dom,
                by_dom.get(dom, ()),
                policy,
                eff_min_days,
                eff_min_pct,
                pol_target,
                sub_lbl,
            )
            for dom in eval_doms
        ]
        all_ready = bool(results) and all(item["ready"] for item in results)
        return {
            "ready": all_ready,
            "status": "READY" if all_ready else "BLOCKED",
            "target_policy": pol_target,
            "min_days": eff_min_days,
            "min_pass_pct": eff_min_pct,
            "mail_subdomain": sub_lbl,
            "reports_evaluated": kept_cnt,
            "duplicates_skipped": dup_cnt,
            "first_party_domains": list(policy.allDomains()),
            "domains": results,
        }

    @staticmethod
    def _wrapLine(text: str, width: int, indent: str = "  ") -> List[str]:
        """Wrap text onto <= width lines without dropping DNS tokens."""
        clean = str(text or "").replace("\x60", "'").replace("\n", " ").strip()
        if len(clean) <= width:
            return [clean]
        out: List[str] = []
        cur = ""
        for tok in clean.split(" "):
            pref = "" if not out else indent
            cand = f"{cur} {tok}" if cur else f"{pref}{tok}"
            if len(cand) <= width:
                cur = cand
                continue
            if cur:
                out.append(cur)
            chunk = f"{indent}{tok}"
            while len(chunk) > width:
                out.append(chunk[:width])
                chunk = f"{indent}{chunk[width:]}"
            cur = chunk
        if cur:
            out.append(cur)
        return out

    @classmethod
    def renderReport(cls, result: Mapping[str, Any]) -> str:
        """Render zero-backtick strictly <= 80-column graduation summary."""
        w = cls.MAX_TABLE_WIDTH
        hdr = (
            f"DMARC GRADUATION | target=p={result.get('target_policy', 'quarantine')} "
            f"min_days={result.get('min_days', 14)} "
            f"min_pass={float(result.get('min_pass_pct', 100.0)):.1f}% "
            f"status={result.get('status', 'BLOCKED')}"
        )
        lines: List[str] = [
            hdr[:w],
            "-" * 78,
            f"{'Domain':<22} {'Cur':<6} {'Days':>6} {'Msgs':>6} "
            f"{'Pass%':>6} {'SubIso':<6} {'Status':<8}",
            "-" * 78,
        ]
        doms = result.get("domains") or ()
        if not doms:
            lines.append("(no target domains evaluated)")
        for item in doms:
            dom_s = str(item.get("domain") or "")[:22]
            cur_s = str(item.get("current_policy") or "none")[:6]
            days_f = float((item.get("span") or {}).get("span_days") or 0.0)
            msgs = int(item.get("messages") or 0)
            pct = float(item.get("pass_pct") or 0.0)
            iso_s = "OK" if (item.get("subdomain_isolation") or {}).get("isolated") else "MIXED"
            st_s = str(item.get("status") or "BLOCKED")[:8]
            lines.append(
                f"{dom_s:<22} {cur_s:<6} {days_f:>6.1f} {msgs:>6d} "
                f"{pct:>5.1f}% {iso_s:<6} {st_s:<8}"
            )
        for item in doms:
            dom = str(item.get("domain") or "")
            if item.get("ready") and item.get("recommended_dns"):
                lines.extend(["", f"DNS UPGRADE LINES ({dom}):"])
                for dns_ln in (item["recommended_dns"].get("lines") or ()):
                    lines.extend(cls._wrapLine(f"- {dns_ln}", w, indent="    "))
            else:
                lines.extend(["", f"BLOCKERS ({dom}):"])
                for blk in item.get("blockers") or ("Blocked.",):
                    lines.extend(cls._wrapLine(f"- {blk}", w, indent="  "))
        return "\n".join(lines).replace("\x60", "'") + "\n"
