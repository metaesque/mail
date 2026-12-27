"""Offline unit tests for mxy.mail.cli.DmarcRuaAnalyzer."""

import argparse
from email.message import EmailMessage
import gzip
import io
import json
from pathlib import Path
import tempfile
from typing import Dict, List, Tuple
from unittest import mock
import unittest
import zipfile

from mxy.mail import cli  # DmarcRuaAnalyzer
from mxy.mail import core  # Paths


def _buildRuaXml(
    domain: str = "haysinnovation.ca",
    report_id: str = "rpt-1001",
    org_name: str = "google.com",
    policy_p: str = "reject",
    records: List[Tuple[str, int, str, str, str]] = None,
    ns: str = "",
    begin_ts: int = 1765000000,
    end_ts: int = 1765086400,
) -> bytes:
    """Build synthetic RFC 7489 DMARC RUA XML bytes safely."""
    lt, gt = "\x3c", "\x3e"
    rows = records or [
        ("209.85.220.41", 12, "none", "pass", "pass"),
        ("198.51.100.99", 3, "reject", "fail", "fail"),
    ]
    xmlns = f' xmlns="{ns}"' if ns else ""
    parts = [
        f'{lt}?xml version="1.0" encoding="UTF-8"?{gt}',
        f"{lt}feedback{xmlns}{gt}",
        f"{lt}report_metadata{gt}"
        f"{lt}org_name{gt}{org_name}{lt}/org_name{gt}"
        f"{lt}report_id{gt}{report_id}{lt}/report_id{gt}"
        f"{lt}date_range{gt}{lt}begin{gt}{begin_ts}{lt}/begin{gt}"
        f"{lt}end{gt}{end_ts}{lt}/end{gt}{lt}/date_range{gt}"
        f"{lt}/report_metadata{gt}",
        f"{lt}policy_published{gt}"
        f"{lt}domain{gt}{domain}{lt}/domain{gt}"
        f"{lt}adkim{gt}r{lt}/adkim{gt}{lt}aspf{gt}r{lt}/aspf{gt}"
        f"{lt}p{gt}{policy_p}{lt}/p{gt}{lt}sp{gt}{policy_p}{lt}/sp{gt}"
        f"{lt}pct{gt}100{lt}/pct{gt}{lt}/policy_published{gt}",
    ]
    for ip, cnt, disp, dkim, spf in rows:
        parts.append(
            f"{lt}record{gt}{lt}row{gt}"
            f"{lt}source_ip{gt}{ip}{lt}/source_ip{gt}"
            f"{lt}count{gt}{cnt}{lt}/count{gt}"
            f"{lt}policy_evaluated{gt}"
            f"{lt}disposition{gt}{disp}{lt}/disposition{gt}"
            f"{lt}dkim{gt}{dkim}{lt}/dkim{gt}"
            f"{lt}spf{gt}{spf}{lt}/spf{gt}"
            f"{lt}/policy_evaluated{gt}{lt}/row{gt}"
            f"{lt}identifiers{gt}{lt}header_from{gt}{domain}"
            f"{lt}/header_from{gt}{lt}/identifiers{gt}"
            f"{lt}auth_results{gt}"
            f"{lt}dkim{gt}{lt}domain{gt}{domain}{lt}/domain{gt}"
            f"{lt}result{gt}{dkim}{lt}/result{gt}{lt}/dkim{gt}"
            f"{lt}spf{gt}{lt}domain{gt}{domain}{lt}/domain{gt}"
            f"{lt}result{gt}{spf}{lt}/result{gt}{lt}/spf{gt}"
            f"{lt}/auth_results{gt}{lt}/record{gt}"
        )
    parts.append(f"{lt}/feedback{gt}")
    return "\n".join(parts).encode("utf-8")


class _FakeDmarcImap:
    """In-memory read-only IMAP stub verifying zero delete/expunge calls."""

    def __init__(self, rfc822_by_uid: Dict[bytes, bytes]) -> None:
        """Bind UID-to-RFC822 map and record IMAP commands."""
        self.rfc822_by_uid = rfc822_by_uid
        self.readonly_calls: List[bool] = []
        self.deleted = False
        self.logged_out = False

    def select(
        self, box: str, readonly: bool = True
    ) -> Tuple[str, List[bytes]]:
        """Record readonly mailbox selection."""
        _ = box
        self.readonly_calls.append(bool(readonly))
        return "OK", [b"1"]

    def response(self, code: str) -> Tuple[str, List[bytes]]:
        """Return synthetic UIDVALIDITY tuple."""
        return code, [b"9910"]

    def uid(self, cmd: str, *args: object) -> Tuple[str, List[object]]:
        """Handle read-only SEARCH and FETCH commands."""
        if cmd == "STORE":
            self.deleted = True
            return "NO", []
        if cmd == "SEARCH":
            return "OK", [b" ".join(sorted(self.rfc822_by_uid.keys()))]
        if cmd == "FETCH":
            uid_b = bytes(args[0])  # type: ignore[arg-type]
            raw = self.rfc822_by_uid.get(uid_b)
            if raw is None:
                return "OK", []
            return "OK", [(b"1 (UID " + uid_b + b" RFC822)", raw)]
        return "OK", []

    def expunge(self) -> Tuple[str, List[bytes]]:
        """Flag forbidden expunge call."""
        self.deleted = True
        return "NO", []

    def logout(self) -> Tuple[str, List[bytes]]:
        """Record clean logout."""
        self.logged_out = True
        return "BYE", [b"Logged out"]


class TestDmarcRuaAnalyzer(unittest.TestCase):
    """Verify DMARC RUA archive parsing, IMAP seam, rollups, and <=80c tables."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_parseXmlBytes(self) -> None:
        """Verify XML namespace parsing and DOCTYPE/size security rejections."""
        analyzer = cli.DmarcRuaAnalyzer(max_bytes=2048)
        raw = _buildRuaXml(
            domain="metaxy.org",
            report_id="ns-1",
            ns="urn:ietf:params:xml:ns:dmarc-2.0",
        )
        rep = analyzer.parseXmlBytes(raw, source="ns.xml")
        self.assertEqual(rep["policy"]["domain"], "metaxy.org")
        self.assertEqual(rep["policy"]["p"], "reject")
        self.assertEqual(len(rep["records"]), 2)
        self.assertTrue(rep["records"][0]["dmarc_pass"])
        self.assertFalse(rep["records"][1]["dmarc_pass"])

        lt, gt = "\x3c", "\x3e"
        with self.assertRaises(ValueError):
            analyzer.parseXmlBytes(
                f"{lt}!DOCTYPE x{gt}{lt}feedback/{gt}".encode("utf-8")
            )
        with self.assertRaises(ValueError):
            analyzer.parseXmlBytes(b"x" * 3000)

    def test_loadPath_archives(self) -> None:
        """Verify .xml, .xml.gz, .zip, .eml parsing and corrupt handling."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "a_raw.xml").write_bytes(
                _buildRuaXml("haysinnovation.ca", "r-xml")
            )
            (root / "b_comp.xml.gz").write_bytes(
                gzip.compress(_buildRuaXml("hq.example.com", "r-gz"))
            )
            z_buf = io.BytesIO()
            with zipfile.ZipFile(z_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "google!metaxy.org!1.xml",
                    _buildRuaXml("metaxy.org", "r-zip"),
                )
            (root / "c_pack.zip").write_bytes(z_buf.getvalue())

            eml = EmailMessage()
            eml["From"] = "noreply-dmarc-support@google.com"
            eml["To"] = "admin@haysinnovation.ca"
            eml["Subject"] = "Report domain: haysinnovation.ca"
            eml.set_content("DMARC aggregate report attached.")
            eml.add_attachment(
                gzip.compress(_buildRuaXml("haysinnovation.ca", "r-eml")),
                maintype="application",
                subtype="gzip",
                filename="google!haysinnovation.ca!2.xml.gz",
            )
            (root / "d_mail.eml").write_bytes(eml.as_bytes())
            (root / "e_corrupt.zip").write_bytes(b"not-a-zip")

            analyzer = cli.DmarcRuaAnalyzer()
            reps, errs = analyzer.loadPath(root)
            self.assertEqual(len(reps), 4)
            self.assertEqual(len(errs), 1)
            doms = {r["policy"]["domain"] for r in reps}
            self.assertEqual(
                doms, {"haysinnovation.ca", "hq.example.com", "metaxy.org"}
            )

    def test_loadImap(self) -> None:
        """Verify read-only IMAP RUA fetch extracts attachments and logs out."""
        eml = EmailMessage()
        eml["From"] = "dmarcreport@microsoft.com"
        eml["To"] = "admin@haysinnovation.ca"
        eml["Subject"] = "Report Domain: haysinnovation.ca Report-ID: ms-77"
        eml.set_content("See attached zip.")
        z_buf = io.BytesIO()
        with zipfile.ZipFile(z_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "ms!haysinnovation.ca!77.xml",
                _buildRuaXml("haysinnovation.ca", "ms-77", "microsoft.com"),
            )
        eml.add_attachment(
            z_buf.getvalue(),
            maintype="application",
            subtype="zip",
            filename="ms!haysinnovation.ca!77.zip",
        )
        fake = _FakeDmarcImap({b"42": eml.as_bytes()})
        analyzer = cli.DmarcRuaAnalyzer(imap_factory=lambda: fake)
        reps, errs = analyzer.loadImap(
            user_email="wade@hq.example.com", domains=("haysinnovation.ca",), days=14
        )
        self.assertEqual(errs, [])
        self.assertEqual(len(reps), 1)
        self.assertEqual(reps[0]["report_id"], "ms-77")
        self.assertTrue(all(fake.readonly_calls))
        self.assertFalse(fake.deleted)
        self.assertTrue(fake.logged_out)

    def test_summarize_dedup(self) -> None:
        """Verify duplicate report suppression and SPF/DKIM alignment totals."""
        analyzer = cli.DmarcRuaAnalyzer()
        r1 = analyzer.parseXmlBytes(
            _buildRuaXml(
                "haysinnovation.ca",
                "dup-1",
                records=[
                    ("209.85.220.41", 10, "none", "pass", "pass"),
                    ("198.51.100.5", 2, "quarantine", "pass", "fail"),
                    ("203.0.113.9", 3, "reject", "fail", "fail"),
                ],
            )
        )
        r2 = analyzer.parseXmlBytes(_buildRuaXml("hq.example.com", "other-1"))
        summary = cli.DmarcRuaAnalyzer.summarize(
            [r1, dict(r1), r2], domains=("haysinnovation.ca",)
        )
        self.assertEqual(summary["reports_parsed"], 1)
        self.assertEqual(summary["duplicates_skipped"], 1)
        self.assertEqual(summary["total_messages"], 15)
        self.assertEqual(summary["dmarc_pass_total"], 12)
        self.assertEqual(summary["dmarc_fail_total"], 3)
        dom = summary["domains"][0]
        self.assertEqual(dom["spf_aligned"], 10)
        self.assertEqual(dom["dkim_aligned"], 12)
        self.assertEqual(dom["dispositions"]["quarantine"], 2)
        self.assertEqual(dom["dispositions"]["reject"], 3)

    def test_renderReport(self) -> None:
        """Verify <=80-column ASCII width and zero backticks on long fields."""
        analyzer = cli.DmarcRuaAnalyzer()
        rep = analyzer.parseXmlBytes(
            _buildRuaXml(
                domain="very-long-subdomain.haysinnovation.ca",
                report_id="long-1",
                records=[
                    ("2001:0db8:85a3:0000:0000:8a2e:0370:7334", 5, "reject", "fail", "fail")
                ],
            )
        )
        summary = cli.DmarcRuaAnalyzer.summarize(
            [rep], errors=["bad_file.zip: corrupt payload \x60sample\x60"]
        )
        rendered = cli.DmarcRuaAnalyzer.renderReport(summary)
        self._assertHas("DMARC RUA SUMMARY", rendered)
        self._assertHas("SOURCE IP ALIGNMENT", rendered)
        self.assertTrue("\x60" not in rendered)
        for line in rendered.splitlines():
            self.assertLessEqual(
                len(line),
                80,
                f"Line exceeded 80 cols ({len(line)}): {line!r}",
            )

    def test_resolveTarget(self) -> None:
        """Verify --target resolves dotted domains and discovered projects."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            paths.configPath.write_text(
                json.dumps(
                    {
                        "project_slug": "hcip",
                        "gmail_user": "wade@haysinnovation.ca",
                        "first_party_domains": ["ag.haysinnovation.ca"],
                    }
                ),
                encoding="utf-8",
            )
            dom_res = cli.DmarcRuaAnalyzer.resolveTarget(
                "HaysInnovation.ca", root
            )
            self.assertEqual(dom_res["domains"], ["haysinnovation.ca"])
            proj_res = cli.DmarcRuaAnalyzer.resolveTarget("hcip", root)
            self.assertEqual(proj_res["project_slug"], "hcip")
            self.assertEqual(proj_res["gmail_user"], "wade@haysinnovation.ca")
            self.assertTrue("ag.haysinnovation.ca" in proj_res["domains"])

    def test_dispatchCli(self) -> None:
        """Verify syncCliFlags, registerCli, table output, and --json-out."""
        vflags = {"--only"}
        cmds = cli.DmarcRuaAnalyzer.syncCliFlags(("status",), vflags)
        self.assertEqual(cmds, ("status", "dmarc"))
        self.assertTrue("--target" in vflags and "--json-out" in vflags)

        parser = argparse.ArgumentParser(prog="rfq")
        sub = parser.add_subparsers(dest="subcommand")
        cli.DmarcRuaAnalyzer.registerCli(
            sub,
            lambda: argparse.ArgumentParser(add_help=False),
            argparse.RawDescriptionHelpFormatter,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            xml_p = root / "rpt.xml"
            xml_p.write_bytes(_buildRuaXml("haysinnovation.ca", "cli-1"))
            out_js = root / "dmarc_out.json"
            args = parser.parse_args(
                [
                    "dmarc",
                    str(xml_p),
                    "--target",
                    "haysinnovation.ca",
                    "--json-out",
                    str(out_js),
                ]
            )
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                res = cli.DmarcRuaAnalyzer.dispatchCli(args, root)
            self.assertEqual(res["reports_parsed"], 1)
            self.assertTrue(out_js.is_file())
            stdout = buf.getvalue()
            self._assertHas("haysinnovation.ca", stdout)
            for ln in stdout.splitlines():
                self.assertLessEqual(len(ln), 80)

            empty_args = parser.parse_args(["dmarc"])
            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as ctx_err:
                    cli.DmarcRuaAnalyzer.dispatchCli(empty_args, root)
            self.assertEqual(ctx_err.exception.code, 2)

    def test_dispatchCli_grad(self) -> None:
        """Verify --graduation-check CLI pass and blocked flows with <=80c output."""
        vflags: set[str] = set()
        cli.DmarcRuaAnalyzer.syncCliFlags((), vflags)
        for flag in ("--min-days", "--min-pass-pct", "--target-policy", "--mail-subdomain"):
            self.assertTrue(flag in vflags)
        self.assertTrue("--graduation-check" not in vflags)

        parser = argparse.ArgumentParser(prog="rfq")
        sub = parser.add_subparsers(dest="subcommand")
        cli.DmarcRuaAnalyzer.registerCli(
            sub,
            lambda: argparse.ArgumentParser(add_help=False),
            argparse.RawDescriptionHelpFormatter,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            clean_dir = root / "clean_14d"
            clean_dir.mkdir()
            base_ts = 1764979200
            clean_rows = [("209.85.220.41", 10, "none", "pass", "pass")]
            for day in range(14):
                (clean_dir / f"d{day:02d}.xml").write_bytes(
                    _buildRuaXml(
                        domain="haysinnovation.ca",
                        report_id=f"clean-{day}",
                        policy_p="none",
                        records=clean_rows,
                        begin_ts=base_ts + day * 86400,
                        end_ts=base_ts + (day + 1) * 86400,
                    )
                )
            out_js = root / "grad_ready.json"
            args = parser.parse_args(
                [
                    "dmarc",
                    str(clean_dir),
                    "--target",
                    "haysinnovation.ca",
                    "--graduation-check",
                    "--target-policy",
                    "reject",
                    "--json-out",
                    str(out_js),
                ]
            )
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                res = cli.DmarcRuaAnalyzer.dispatchCli(args, root)
            self.assertTrue(res["graduation"]["ready"])
            saved = json.loads(out_js.read_text(encoding="utf-8"))
            self.assertTrue(saved["graduation"]["ready"])
            stdout = buf.getvalue()
            self._assertHas("DMARC GRADUATION", stdout)
            self._assertHas("p=reject", stdout)
            self.assertTrue("\x60" not in stdout)
            for ln in stdout.splitlines():
                self.assertLessEqual(len(ln), 80)

            short_dir = root / "short_2d"
            short_dir.mkdir()
            for day in range(2):
                (short_dir / f"s{day}.xml").write_bytes(
                    _buildRuaXml(
                        domain="hq.example.com",
                        report_id=f"short-{day}",
                        policy_p="none",
                        records=clean_rows,
                        begin_ts=base_ts + day * 86400,
                        end_ts=base_ts + (day + 1) * 86400,
                    )
                )
            blk_args = parser.parse_args(
                [
                    "dmarc",
                    str(short_dir),
                    "--target",
                    "hq.example.com",
                    "--graduation-check",
                    "--min-days",
                    "14",
                ]
            )
            blk_buf = io.StringIO()
            with mock.patch("sys.stdout", blk_buf):
                blk_res = cli.DmarcRuaAnalyzer.dispatchCli(blk_args, root)
            self.assertFalse(blk_res["graduation"]["ready"])
            blk_out = blk_buf.getvalue()
            self._assertHas("BLOCKERS (hq.example.com):", blk_out)
            for ln in blk_out.splitlines():
                self.assertLessEqual(len(ln), 80)


if __name__ == "__main__":
    unittest.main()
