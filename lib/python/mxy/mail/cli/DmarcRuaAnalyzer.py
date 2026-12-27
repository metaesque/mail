"""RFC 7489 DMARC RUA aggregate report parser, IMAP reader, and CLI table."""

import argparse
import email
import email.policy
import gzip
import imaplib
import io
import json
import os
from pathlib import Path
import ssl
import sys
from typing import (
    Any,
    Callable,
    ClassVar,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)
import xml.etree.ElementTree as ET
import zipfile

from mxy.core import mail as common_mail  # AccountConfig, ImapClient
from mxy.mail import core  # IdentityPolicy, Paths, ProjectConfig
from mxy.mail import message  # DmarcGraduationEvaluator


class DmarcRuaAnalyzer:
    """Parses local or IMAP DMARC RUA reports and renders <=80-col tables."""

    CLI_SUBCOMMANDS: ClassVar[Tuple[str, ...]] = ("dmarc",)
    CLI_VALUE_FLAGS: ClassVar[Tuple[str, ...]] = (
        "--target", "--domain", "--path", "--mailbox",
        "--days", "--user", "--json-out",
        "--min-days", "--min-pass-pct", "--target-policy", "--mail-subdomain",
    )
    MAX_DECOMPRESS_BYTES: ClassVar[int] = 10 * 1024 * 1024
    MAX_ZIP_MEMBERS: ClassVar[int] = 64
    MAX_TABLE_WIDTH: ClassVar[int] = 80
    DEFAULT_MAILBOX: ClassVar[str] = "[Gmail]/All Mail"
    DEFAULT_DAYS: ClassVar[int] = 30
    IMAP_HOST: ClassVar[str] = "imap.gmail.com"
    IMAP_PORT_SSL: ClassVar[int] = 993
    SUPPORTED_SUFFIXES: ClassVar[Tuple[str, ...]] = (
        ".xml", ".xml.gz", ".gz", ".zip", ".eml",
    )

    def __init__(
        self,
        imap_factory: Optional[Callable[[], Any]] = None,
        max_bytes: int = MAX_DECOMPRESS_BYTES,
    ) -> None:
        """Bind optional injectable IMAP factory and decompression byte cap."""
        self.imap_factory = imap_factory
        self.max_bytes = max(int(max_bytes), 1024)

    @staticmethod
    def _localTag(tag: str) -> str:
        """Strip optional XML namespace prefix from an ElementTree tag."""
        return tag.rsplit("}", 1)[-1].strip().lower()

    @classmethod
    def _child(cls, elem: Optional[ET.Element], name: str) -> Optional[ET.Element]:
        """Return first direct child element matching lowercase local name."""
        if elem is None:
            return None
        want = name.lower()
        return next((c for c in elem if cls._localTag(c.tag) == want), None)

    @classmethod
    def _children(cls, elem: Optional[ET.Element], name: str) -> List[ET.Element]:
        """Return all direct child elements matching lowercase local name."""
        if elem is None:
            return []
        want = name.lower()
        return [c for c in elem if cls._localTag(c.tag) == want]

    @classmethod
    def _text(cls, elem: Optional[ET.Element], name: str, default: str = "") -> str:
        """Return stripped text of direct child name or default when absent."""
        node = cls._child(elem, name)
        return default if (node is None or node.text is None) else node.text.strip()

    @staticmethod
    def _readBounded(stream: Any, max_bytes: int, label: str) -> bytes:
        """Read stream up to max_bytes, raising ValueError if cap exceeded."""
        raw = stream.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError(
                f"Decompressed payload {label} exceeds {max_bytes} byte limit."
            )
        return bytes(raw)

    @classmethod
    def _parseRecord(cls, rec_el: ET.Element) -> Dict[str, Any]:
        """Parse one RFC 7489 DMARC record element into a normalized dict."""
        row = cls._child(rec_el, "row")
        pe = cls._child(row, "policy_evaluated")
        idents = cls._child(rec_el, "identifiers")
        auth = cls._child(rec_el, "auth_results")
        try:
            cnt = max(int(cls._text(row, "count", "0") or 0), 0)
        except ValueError:
            cnt = 0
        dkim_eval = cls._text(pe, "dkim", "fail").lower()
        spf_eval = cls._text(pe, "spf", "fail").lower()
        dkim_auth = [
            {
                "domain": cls._text(d, "domain").lower(),
                "result": cls._text(d, "result", "none").lower(),
                "selector": cls._text(d, "selector"),
            }
            for d in cls._children(auth, "dkim")
        ]
        spf_auth = [
            {
                "domain": cls._text(s, "domain").lower(),
                "result": cls._text(s, "result", "none").lower(),
            }
            for s in cls._children(auth, "spf")
        ]
        return {
            "source_ip": cls._text(row, "source_ip", "unknown"),
            "count": cnt,
            "disposition": cls._text(pe, "disposition", "none").lower(),
            "dkim_aligned": dkim_eval == "pass",
            "spf_aligned": spf_eval == "pass",
            "dmarc_pass": dkim_eval == "pass" or spf_eval == "pass",
            "header_from": cls._text(idents, "header_from").lower(),
            "envelope_from": cls._text(idents, "envelope_from").lower(),
            "dkim_auth": dkim_auth,
            "spf_auth": spf_auth,
        }

    def parseXmlBytes(self, raw_xml: bytes, source: str = "<memory>") -> Dict[str, Any]:
        """Parse raw RFC 7489 DMARC RUA XML bytes into a report dictionary."""
        if len(raw_xml) > self.max_bytes:
            raise ValueError(f"XML payload {source} exceeds {self.max_bytes} byte limit.")
        head = raw_xml[:4096].upper()
        if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
            raise ValueError(f"Rejected XML with DOCTYPE/ENTITY in {source}.")
        try:
            root = ET.fromstring(raw_xml)
        except ET.ParseError as exc:
            raise ValueError(f"Invalid DMARC XML in {source}: {exc}") from exc
        if self._localTag(root.tag) != "feedback":
            raise ValueError(f"Unexpected DMARC root tag {root.tag!r} in {source}.")
        meta = self._child(root, "report_metadata")
        dr = self._child(meta, "date_range")
        pol = self._child(root, "policy_published")
        dom = self._text(pol, "domain").lower()
        if not dom:
            raise ValueError(f"Missing policy_published/domain in {source}.")
        return {
            "source": source,
            "org_name": self._text(meta, "org_name", "unknown"),
            "report_id": self._text(meta, "report_id", ""),
            "begin": self._text(dr, "begin", ""),
            "end": self._text(dr, "end", ""),
            "policy": {
                "domain": dom,
                "p": self._text(pol, "p", "none").lower(),
                "sp": self._text(pol, "sp", "").lower(),
                "adkim": self._text(pol, "adkim", "r").lower(),
                "aspf": self._text(pol, "aspf", "r").lower(),
                "pct": self._text(pol, "pct", "100"),
            },
            "records": [self._parseRecord(el) for el in self._children(root, "record")],
        }

    def _parsePayload(
        self, raw_bytes: bytes, name: str,
        reports: List[Dict[str, Any]], errors: List[str],
    ) -> None:
        """Dispatch .xml, .gz, .zip, or .eml bytes into parsed reports."""
        low = name.lower()
        try:
            if low.endswith(".eml"):
                eml_reps, eml_errs = self.parseEmlBytes(raw_bytes, source=name)
                reports.extend(eml_reps)
                errors.extend(eml_errs)
                return
            if low.endswith(".gz") or raw_bytes[:2] == b"\x1f\x8b":
                with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes)) as gzf:
                    xml_b = self._readBounded(gzf, self.max_bytes, name)
                reports.append(self.parseXmlBytes(xml_b, source=name))
                return
            if low.endswith(".zip") or raw_bytes[:4] == b"PK\x03\x04":
                self._extractZip(raw_bytes, name, reports, errors)
                return
            reports.append(self.parseXmlBytes(raw_bytes, source=name))
        except Exception as exc:
            errors.append(f"{name}: {exc}")

    def _extractZip(
        self, raw_zip: bytes, name: str,
        reports: List[Dict[str, Any]], errors: List[str],
    ) -> None:
        """Safely unpack bounded .xml/.gz members from a DMARC zip archive."""
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > self.MAX_ZIP_MEMBERS:
                raise ValueError(f"Zip {name} exceeds {self.MAX_ZIP_MEMBERS} member cap.")
            matched = 0
            for info in infos:
                if not info.filename.lower().endswith((".xml", ".xml.gz", ".gz")):
                    continue
                matched += 1
                if info.file_size > self.max_bytes:
                    errors.append(f"{name}!{info.filename}: exceeds {self.max_bytes}B cap")
                    continue
                with zf.open(info, "r") as handle:
                    member_b = self._readBounded(
                        handle, self.max_bytes, f"{name}!{info.filename}"
                    )
                self._parsePayload(member_b, f"{name}!{info.filename}", reports, errors)
            if matched == 0:
                errors.append(f"{name}: no XML/GZ members found in zip")

    def parseEmlBytes(
        self, raw_eml: bytes, source: str = "<eml>"
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Extract and parse DMARC RUA attachments from raw RFC822 bytes."""
        msg = email.message_from_bytes(raw_eml, policy=email.policy.default)
        reports: List[Dict[str, Any]] = []
        errors: List[str] = []
        dmarc_types = (
            "application/gzip", "application/x-gzip", "application/zip",
            "application/x-zip-compressed", "text/xml", "application/xml",
        )
        for idx, part in enumerate(msg.walk(), 1):
            if part.is_multipart():
                continue
            fname = str(part.get_filename() or "").strip()
            ctype = str(part.get_content_type() or "").lower()
            if not (fname.lower().endswith((".xml", ".xml.gz", ".gz", ".zip")) or ctype in dmarc_types):
                continue
            payload = part.get_payload(decode=True)
            if payload:
                self._parsePayload(bytes(payload), f"{source}:{fname or f'part-{idx}'}", reports, errors)
        return reports, errors

    def loadPath(self, path_like: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Load DMARC RUA reports from a local file or directory tree."""
        target = Path(path_like).expanduser().resolve()
        reports: List[Dict[str, Any]] = []
        errors: List[str] = []
        if not target.exists():
            errors.append(f"Path not found: {target}")
            return reports, errors
        files = (
            [target]
            if target.is_file()
            else [
                item for item in sorted(target.rglob("*"))
                if item.is_file() and item.name.lower().endswith(self.SUPPORTED_SUFFIXES)
            ]
        )
        for fpath in files:
            try:
                raw_b = fpath.read_bytes()
            except OSError as exc:
                errors.append(f"{fpath.name}: {exc}")
                continue
            self._parsePayload(raw_b, fpath.name, reports, errors)
        return reports, errors

    def _openImap(self, user_email: str) -> Any:
        """Open read-only IMAP connection via seam or AccountConfig/env."""
        if self.imap_factory is not None:
            return self.imap_factory()
        acct = None
        for meth_name in ("resolveAccount", "resolve", "forEmail"):
            fn = getattr(common_mail.AccountConfig, meth_name, None)
            if callable(fn):
                try:
                    acct = fn(user_email)
                except Exception:
                    acct = None
                break
        host = str(getattr(acct, "imap_host", "") or self.IMAP_HOST).strip()
        port = int(getattr(acct, "imap_port", 0) or self.IMAP_PORT_SSL)
        app_pw = str(
            getattr(acct, "app_password", "")
            or getattr(acct, "password", "")
            or os.environ.get("GMAIL_APP_PASSWORD", "")
            or os.environ.get("WMC_IMAP_PASSWORD", "")
        ).strip()
        if not app_pw:
            raise RuntimeError(
                f"IMAP password not configured for {user_email or 'default'}; "
                "set mail_credentials.json or GMAIL_APP_PASSWORD."
            )
        ctx = ssl.create_default_context()
        imap = imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=30)
        imap.login(user_email, app_pw)
        return imap

    def loadImap(
        self,
        user_email: str = "",
        domains: Sequence[str] = (),
        mailbox: str = DEFAULT_MAILBOX,
        days: int = DEFAULT_DAYS,
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Fetch DMARC RUA attachments read-only via IMAP (zero delete/expunge)."""
        reports: List[Dict[str, Any]] = []
        errors: List[str] = []
        terms = ['has:attachment', '(dmarc OR "report domain:" OR "report-id")']
        clean_doms = [d.strip().lower() for d in domains if str(d).strip()]
        if clean_doms:
            terms.append(f"({' OR '.join(chr(34) + d + chr(34) for d in clean_doms)})")
        if int(days) > 0:
            terms.append(f"newer_than:{int(days)}d")
        imap = None
        try:
            imap = self._openImap(user_email)
            ok, _ = common_mail.ImapClient.selectMailbox(imap, mailbox, readonly=True)
            if not ok and mailbox != "INBOX":
                ok, _ = common_mail.ImapClient.selectMailbox(imap, "INBOX", readonly=True)
            if not ok:
                errors.append(f"Unable to select IMAP mailbox {mailbox}")
                return reports, errors
            for uid in common_mail.ImapClient.searchRaw(imap, " ".join(terms)):
                uid_s = uid.decode("ascii", errors="replace")
                typ, data = imap.uid("FETCH", uid, "(RFC822)")
                if typ != "OK" or not data:
                    continue
                raw_b = next(
                    (it[1] for it in data if isinstance(it, tuple) and len(it) >= 2), None
                )
                if isinstance(raw_b, (bytes, bytearray)):
                    reps, errs = self.parseEmlBytes(bytes(raw_b), source=f"imap:uid-{uid_s}")
                    reports.extend(reps)
                    errors.extend(errs)
        finally:
            if imap is not None:
                common_mail.ImapClient.safeLogout(imap)
        return reports, errors

    @staticmethod
    def _emptyDomainBucket(pol: Mapping[str, Any]) -> Dict[str, Any]:
        """Create initial per-domain aggregate counters dictionary."""
        return {
            "domain": str(pol.get("domain") or "").lower(),
            "p": str(pol.get("p") or "none"),
            "sp": str(pol.get("sp") or ""),
            "adkim": str(pol.get("adkim") or "r"),
            "aspf": str(pol.get("aspf") or "r"),
            "pct": str(pol.get("pct") or "100"),
            "reports": 0, "messages": 0, "dmarc_pass": 0,
            "spf_aligned": 0, "dkim_aligned": 0, "fail_count": 0,
            "dispositions": {"none": 0, "quarantine": 0, "reject": 0},
        }

    @classmethod
    def summarize(
        cls,
        reports: Sequence[Mapping[str, Any]],
        domains: Sequence[str] = (),
        errors: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """Deduplicate RUA reports and roll up per-domain and per-IP stats."""
        want_doms = {d.strip().lower() for d in domains if str(d).strip()}
        seen_keys: Set[Tuple[str, str, str]] = set()
        dom_map: Dict[str, Dict[str, Any]] = {}
        ip_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
        dup_cnt, kept_cnt = 0, 0
        for rep in reports:
            pol = rep.get("policy") or {}
            dom = str(pol.get("domain") or "").strip().lower()
            if not dom or (want_doms and dom not in want_doms):
                continue
            r_id = str(rep.get("report_id") or "").strip()
            d_key = (str(rep.get("org_name") or "").lower(), r_id, dom)
            if r_id and d_key in seen_keys:
                dup_cnt += 1
                continue
            seen_keys.add(d_key)
            kept_cnt += 1
            bucket = dom_map.setdefault(dom, cls._emptyDomainBucket(pol))
            bucket["reports"] += 1
            for rec in rep.get("records") or ():
                cnt = int(rec.get("count") or 0)
                d_ok, s_ok, k_ok = bool(rec.get("dmarc_pass")), bool(rec.get("spf_aligned")), bool(rec.get("dkim_aligned"))
                disp = str(rec.get("disposition") or "none").lower()
                bucket["messages"] += cnt
                bucket["dmarc_pass"] += cnt if d_ok else 0
                bucket["fail_count"] += 0 if d_ok else cnt
                bucket["spf_aligned"] += cnt if s_ok else 0
                bucket["dkim_aligned"] += cnt if k_ok else 0
                if disp in bucket["dispositions"]:
                    bucket["dispositions"][disp] += cnt
                ip_k = (dom, str(rec.get("source_ip") or "unknown"))
                row = ip_map.setdefault(ip_k, {
                    "domain": dom, "source_ip": ip_k[1], "messages": 0,
                    "dmarc_pass": 0, "spf_aligned": 0, "dkim_aligned": 0,
                    "fail_count": 0, "disposition": disp,
                })
                row["messages"] += cnt
                row["dmarc_pass"] += cnt if d_ok else 0
                row["spf_aligned"] += cnt if s_ok else 0
                row["dkim_aligned"] += cnt if k_ok else 0
                row["fail_count"] += 0 if d_ok else cnt
                if disp in ("reject", "quarantine"):
                    row["disposition"] = disp
        dom_rows = sorted(dom_map.values(), key=lambda x: (-x["fail_count"], x["domain"]))
        ip_rows = sorted(ip_map.values(), key=lambda x: (-x["fail_count"], -x["messages"], x["source_ip"]))
        tot_msgs = sum(d["messages"] for d in dom_rows)
        tot_pass = sum(d["dmarc_pass"] for d in dom_rows)
        return {
            "reports_parsed": kept_cnt, "duplicates_skipped": dup_cnt,
            "total_messages": tot_msgs, "dmarc_pass_total": tot_pass,
            "dmarc_fail_total": tot_msgs - tot_pass,
            "domains": dom_rows, "sources": ip_rows, "errors": list(errors),
        }

    @staticmethod
    def _clip(text: str, width: int) -> str:
        """Truncate text cleanly to <= width characters."""
        if len(text) <= width:
            return text
        return text[:width] if width <= 1 else text[: width - 1] + "~"

    @staticmethod
    def _pct(num: int, den: int) -> str:
        """Format percentage string cleanly with zero-denominator guard."""
        return "0.0%" if den <= 0 else f"{(num * 100.0 / den):5.1f}%"

    @classmethod
    def renderReport(cls, summary: Mapping[str, Any], fail_only: bool = False) -> str:
        """Render zero-backtick strictly <= 80-column SPF/DKIM ASCII tables."""
        hdr_s = (
            f"DMARC RUA SUMMARY | reports={summary.get('reports_parsed', 0)} "
            f"dups={summary.get('duplicates_skipped', 0)} "
            f"msgs={summary.get('total_messages', 0)} "
            f"fail={summary.get('dmarc_fail_total', 0)}"
        )
        lines: List[str] = [
            cls._clip(hdr_s, cls.MAX_TABLE_WIDTH),
            "-" * 74,
            f"{'Domain':<22} {'Pol':<6} {'Msgs':>6} {'DMARC':>6} {'SPF':>6} {'DKIM':>6} {'Fail':>5} {'Q/R':>7}",
            "-" * 74,
        ]
        dom_rows = summary.get("domains") or ()
        if not dom_rows:
            lines.append("(no matching DMARC RUA reports found)")
        for d in dom_rows:
            tot = int(d["messages"])
            qr = f"{d['dispositions']['quarantine']}/{d['dispositions']['reject']}"
            row = (
                f"{cls._clip(str(d['domain']), 22):<22} {cls._clip(str(d['p']), 6):<6} "
                f"{tot:>6d} {cls._pct(int(d['dmarc_pass']), tot):>6} "
                f"{cls._pct(int(d['spf_aligned']), tot):>6} {cls._pct(int(d['dkim_aligned']), tot):>6} "
                f"{int(d['fail_count']):>5d} {cls._clip(qr, 7):>7}"
            )
            lines.append(cls._clip(row, cls.MAX_TABLE_WIDTH))
        src_rows = [
            s for s in (summary.get("sources") or ())
            if (not fail_only or int(s.get("fail_count") or 0) > 0)
        ]
        if src_rows:
            lines.extend([
                "", "SOURCE IP ALIGNMENT", "-" * 74,
                f"{'Domain':<18} {'Source IP':<18} {'Msgs':>6} {'Pass':>5} {'SPF':>5} {'DKIM':>5} {'Disp':<10}",
                "-" * 74,
            ])
            for s in src_rows:
                row = (
                    f"{cls._clip(str(s['domain']), 18):<18} {cls._clip(str(s['source_ip']), 18):<18} "
                    f"{int(s['messages']):>6d} {int(s['dmarc_pass']):>5d} "
                    f"{int(s['spf_aligned']):>5d} {int(s['dkim_aligned']):>5d} "
                    f"{cls._clip(str(s['disposition']), 10):<10}"
                )
                lines.append(cls._clip(row, cls.MAX_TABLE_WIDTH))
        errs = summary.get("errors") or ()
        if errs:
            lines.extend(["", f"WARNINGS ({len(errs)}):"])
            for err in errs[:10]:
                clean = str(err).replace("\x60", "'").replace("\n", " ")
                lines.append(cls._clip(f"- {clean}", cls.MAX_TABLE_WIDTH))
        return "\n".join(lines).replace("\x60", "'") + "\n"

    @classmethod
    def resolveTarget(
        cls, target: str, projects_root: Path,
        project_slug: Optional[str] = None,
        config: Optional[core.ProjectConfig] = None,
    ) -> Dict[str, Any]:
        """Resolve --target as a domain filter or discovered RFQ project slug."""
        clean_t = str(target or "").strip()
        eff_proj = str(project_slug or "").strip()
        domains: List[str] = []
        eff_cfg = config
        if clean_t:
            if "." not in clean_t and clean_t in core.Paths.discoverProjects(projects_root):
                eff_proj = clean_t
            else:
                domains.append(clean_t.lower())
        if eff_cfg is None and eff_proj:
            paths = core.Paths(projects_root=projects_root, domain_project=eff_proj)
            if paths.configPath.is_file():
                eff_cfg = core.ProjectConfig.load(paths.configPath, domain_project=eff_proj)
        policy = core.IdentityPolicy.fromConfig(eff_cfg)
        if not domains and eff_proj and eff_cfg is not None:
            domains = list(policy.allDomains())
        return {
            "project_slug": eff_proj,
            "domains": sorted(set(domains)),
            "gmail_user": eff_cfg.gmail_user if eff_cfg is not None else "wade@hq.example.com",
            "config": eff_cfg,
        }

    @classmethod
    def syncCliFlags(cls, base_subcommands: Sequence[str], value_flags: Set[str]) -> Tuple[str, ...]:
        """Register dmarc subcommand and value flags onto cli.Parser."""
        merged = [*base_subcommands, *(c for c in cls.CLI_SUBCOMMANDS if c not in base_subcommands)]
        value_flags.update(cls.CLI_VALUE_FLAGS)
        return tuple(merged)

    @classmethod
    def registerCli(
        cls, subparsers: Any, shared_factory: Callable[[], argparse.ArgumentParser],
        fmt_cls: Any, sub_epilog: Optional[str] = None,
    ) -> None:
        """Attach dmarc subparser onto the main RFQ CLI parser."""
        sup = argparse.SUPPRESS
        p_dm = subparsers.add_parser(
            "dmarc", parents=[shared_factory()], formatter_class=fmt_cls,
            epilog=sub_epilog,
            help="Analyze DMARC RUA .xml/.xml.gz/.zip/.eml or IMAP reports",
        )
        p_dm.add_argument(
            "dmarc_files", nargs="*",
            help="Local DMARC RUA .xml, .xml.gz, .zip, .eml files or dirs",
        )
        for flag, kw in (
            ("--path", {"dest": "dmarc_paths", "action": "append", "default": sup}),
            ("--target", {"dest": "dmarc_target", "default": sup}),
            ("--domain", {"dest": "dmarc_domains", "action": "append", "default": sup}),
            ("--imap", {"dest": "dmarc_imap", "action": "store_true", "default": sup}),
            ("--mailbox", {"dest": "dmarc_mailbox", "default": sup}),
            ("--days", {"dest": "dmarc_days", "type": int, "default": sup}),
            ("--user", {"dest": "dmarc_user", "default": sup}),
            ("--json", {"dest": "dmarc_json", "action": "store_true", "default": sup}),
            ("--json-out", {"dest": "dmarc_json_out", "default": sup}),
            ("--fail-only", {"dest": "dmarc_fail_only", "action": "store_true", "default": sup}),
            ("--graduation-check", {"dest": "dmarc_grad_check", "action": "store_true", "default": sup}),
            ("--min-days", {"dest": "dmarc_min_days", "type": int, "default": sup}),
            ("--min-pass-pct", {"dest": "dmarc_min_pass_pct", "type": float, "default": sup}),
            ("--target-policy", {"dest": "dmarc_target_policy", "default": sup}),
            ("--mail-subdomain", {"dest": "dmarc_mail_subdomain", "default": sup}),
        ):
            p_dm.add_argument(flag, **kw)

    @classmethod
    def dispatchCli(
        cls, args: argparse.Namespace, projects_root: Path,
        project_slug: Optional[str] = None,
        config: Optional[core.ProjectConfig] = None,
        imap_factory: Optional[Callable[[], Any]] = None,
    ) -> Dict[str, Any]:
        """Execute rfq dmarc CLI subcommand and emit table or JSON report."""
        resolved = cls.resolveTarget(
            str(getattr(args, "dmarc_target", "") or ""),
            projects_root=projects_root, project_slug=project_slug, config=config,
        )
        doms: List[str] = list(resolved["domains"])
        for raw_d in getattr(args, "dmarc_domains", None) or ():
            doms.extend(p.strip().lower() for p in str(raw_d).split(",") if p.strip())
        doms = sorted(set(doms))
        local_inputs: List[str] = list(getattr(args, "dmarc_files", None) or ())
        local_inputs.extend(getattr(args, "dmarc_paths", None) or ())
        use_imap = bool(getattr(args, "dmarc_imap", False))
        if not local_inputs and not use_imap:
            print("ERROR: Provide local DMARC RUA file/dir paths or pass --imap.", file=sys.stderr)
            sys.exit(2)
        analyzer = cls(imap_factory=imap_factory)
        all_reports: List[Dict[str, Any]] = []
        all_errors: List[str] = []
        for item in local_inputs:
            reps, errs = analyzer.loadPath(item)
            all_reports.extend(reps)
            all_errors.extend(errs)
        if use_imap:
            user = str(getattr(args, "dmarc_user", "") or resolved["gmail_user"]).strip()
            mbox = str(getattr(args, "dmarc_mailbox", "") or cls.DEFAULT_MAILBOX).strip()
            raw_days = getattr(args, "dmarc_days", None)
            days = cls.DEFAULT_DAYS if raw_days is None else int(raw_days)
            reps, errs = analyzer.loadImap(user_email=user, domains=doms, mailbox=mbox, days=days)
            all_reports.extend(reps)
            all_errors.extend(errs)
        summary = cls.summarize(all_reports, domains=doms, errors=all_errors)
        grad: Optional[Dict[str, Any]] = None
        if bool(getattr(args, "dmarc_grad_check", False)):
            ev = message.DmarcGraduationEvaluator
            raw_md = getattr(args, "dmarc_min_days", None)
            raw_mp = getattr(args, "dmarc_min_pass_pct", None)
            grad = ev.evaluate(
                all_reports,
                domains=doms,
                config=resolved["config"],
                min_days=ev.DEFAULT_MIN_DAYS if raw_md is None else int(raw_md),
                min_pass_pct=ev.DEFAULT_MIN_PASS_PCT if raw_mp is None else float(raw_mp),
                target_policy=str(getattr(args, "dmarc_target_policy", "") or ev.DEFAULT_TARGET_POLICY),
                mail_subdomain=str(getattr(args, "dmarc_mail_subdomain", "") or ev.DEFAULT_MAIL_SUBDOMAIN),
            )
            summary["graduation"] = grad
        json_out = getattr(args, "dmarc_json_out", None)
        if json_out:
            out_p = Path(str(json_out)).expanduser().resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        if bool(getattr(args, "dmarc_json", False)):
            print(json.dumps(summary, indent=2))
        else:
            print(cls.renderReport(summary, fail_only=bool(getattr(args, "dmarc_fail_only", False))), end="")
            if grad is not None:
                print("\n" + message.DmarcGraduationEvaluator.renderReport(grad), end="")
        return summary
