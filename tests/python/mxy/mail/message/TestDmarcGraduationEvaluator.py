"""Offline unit tests for mxy.mail.message.DmarcGraduationEvaluator."""

import unittest
from typing import Any, Dict, List

from mxy.mail import core  # ProjectConfig
from mxy.mail import message  # DmarcGraduationEvaluator


def _makeReport(
    domain: str,
    report_id: str,
    begin_ts: int,
    end_ts: int,
    policy_p: str = "none",
    records: List[Dict[str, Any]] | None = None,
    org_name: str = "google.com",
) -> Dict[str, Any]:
    """Build synthetic normalized DMARC RUA report dict matching analyzer."""
    rows = records if records is not None else [
        {
            "source_ip": "209.85.220.41",
            "count": 10,
            "disposition": "none",
            "dkim_aligned": True,
            "spf_aligned": True,
            "dmarc_pass": True,
            "header_from": domain,
            "envelope_from": domain,
            "dkim_auth": [{"domain": domain, "result": "pass", "selector": "google"}],
            "spf_auth": [{"domain": domain, "result": "pass"}],
        }
    ]
    return {
        "source": f"{report_id}.xml",
        "org_name": org_name,
        "report_id": report_id,
        "begin": str(begin_ts),
        "end": str(end_ts),
        "policy": {
            "domain": domain,
            "p": policy_p,
            "sp": policy_p,
            "adkim": "r",
            "aspf": "r",
            "pct": "100",
        },
        "records": rows,
    }


def _buildMultiDayReports(
    domain: str,
    num_days: int,
    base_ts: int = 1764979200,
    records: List[Dict[str, Any]] | None = None,
) -> List[Dict[str, Any]]:
    """Build num_days consecutive 24h UTC-aligned DMARC RUA reports."""
    return [
        _makeReport(
            domain=domain,
            report_id=f"{domain}-d{idx}",
            begin_ts=base_ts + idx * 86400,
            end_ts=base_ts + (idx + 1) * 86400,
            records=records,
        )
        for idx in range(num_days)
    ]


class TestDmarcGraduationEvaluator(unittest.TestCase):
    """Verify multi-day DMARC graduation gates, isolation checks, and DNS output."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_computeSpan(self) -> None:
        """Verify observation span_days and distinct UTC dates computation."""
        reps = _buildMultiDayReports("haysinnovation.ca", 14)
        span = message.DmarcGraduationEvaluator.computeSpan(reps)
        self.assertEqual(span["span_days"], 14.0)
        self.assertEqual(span["distinct_days"], 14)
        self.assertTrue(len(span["start_date"]) == 10)

        midday = _buildMultiDayReports(
            "haysinnovation.ca", 14, base_ts=1765000000
        )
        mid_span = message.DmarcGraduationEvaluator.computeSpan(midday)
        self.assertEqual(mid_span["span_days"], 14.0)
        self.assertEqual(mid_span["distinct_days"], 15)

        empty = message.DmarcGraduationEvaluator.computeSpan([])
        self.assertEqual(empty["span_days"], 0.0)
        self.assertEqual(empty["distinct_days"], 0)

    def test_recommendedDns(self) -> None:
        """Verify exact DNS TXT records for quarantine, reject, SPF, and mail sub."""
        rec_q = message.DmarcGraduationEvaluator.recommendedDns(
            "haysinnovation.ca", target_policy="quarantine", mail_subdomain="mail"
        )
        self._assertHas("p=quarantine", rec_q["records"]["dmarc_target"])
        self._assertHas("p=reject", rec_q["records"]["dmarc_reject"])
        self._assertHas("include:_spf.google.com -all", rec_q["records"]["spf_strict"])
        self._assertHas("mail.haysinnovation.ca TXT", rec_q["records"]["mail_subdomain_spf"])
        self._assertHas(
            "_dmarc.mail.haysinnovation.ca TXT", rec_q["records"]["mail_subdomain_dmarc"]
        )

        rec_r = message.DmarcGraduationEvaluator.recommendedDns(
            "hq.example.com", target_policy="reject", mail_subdomain="alerts"
        )
        self._assertHas("p=reject", rec_r["records"]["dmarc_target"])
        self._assertHas("alerts.hq.example.com TXT", rec_r["records"]["mail_subdomain_spf"])

        with self.assertRaises(ValueError):
            message.DmarcGraduationEvaluator.recommendedDns("hq.example.com", target_policy="none")
        with self.assertRaises(ValueError):
            message.DmarcGraduationEvaluator.recommendedDns("hq.example.com", mail_subdomain="bad_sub!")

    def test_checkSubdomainIsolation_clean(self) -> None:
        """Verify aligned apex Workspace mail and isolated mail subdomain pass."""
        rows = [
            {
                "count": 15,
                "dmarc_pass": True,
                "spf_aligned": True,
                "dkim_aligned": True,
                "header_from": "haysinnovation.ca",
                "envelope_from": "haysinnovation.ca",
                "dkim_auth": [{"domain": "haysinnovation.ca", "result": "pass"}],
                "spf_auth": [{"domain": "haysinnovation.ca", "result": "pass"}],
            },
            {
                "count": 4,
                "dmarc_pass": True,
                "spf_aligned": True,
                "dkim_aligned": True,
                "header_from": "mail.haysinnovation.ca",
                "envelope_from": "mail.haysinnovation.ca",
                "dkim_auth": [{"domain": "mail.haysinnovation.ca", "result": "pass"}],
                "spf_auth": [{"domain": "mail.haysinnovation.ca", "result": "pass"}],
            },
        ]
        res = message.DmarcGraduationEvaluator.checkSubdomainIsolation(
            "haysinnovation.ca", rows
        )
        self.assertTrue(res["isolated"])
        self.assertEqual(res["subdomain_messages"], 4)
        self.assertEqual(res["apex_unisolated_messages"], 0)
        self.assertEqual(res["blockers"], [])

    def test_checkSubdomainIsolation_mixed(self) -> None:
        """Verify third-party transactional sender on apex flags isolation blocker."""
        rows = [
            {
                "count": 6,
                "dmarc_pass": True,
                "spf_aligned": False,
                "dkim_aligned": True,
                "header_from": "haysinnovation.ca",
                "envelope_from": "bounce.sendgrid.net",
                "dkim_auth": [{"domain": "haysinnovation.ca", "result": "pass"}],
                "spf_auth": [{"domain": "sendgrid.net", "result": "pass"}],
            }
        ]
        res = message.DmarcGraduationEvaluator.checkSubdomainIsolation(
            "haysinnovation.ca", rows, mail_subdomain="mail"
        )
        self.assertFalse(res["isolated"])
        self.assertEqual(res["apex_unisolated_messages"], 6)
        self.assertTrue("sendgrid.net" in res["apex_mixed_senders"])
        self.assertEqual(len(res["blockers"]), 1)

    def test_evaluate_ready(self) -> None:
        """Verify 14-day 100% aligned reports across first-party domains pass."""
        reps = (
            _buildMultiDayReports("haysinnovation.ca", 14)
            + _buildMultiDayReports("hq.example.com", 15)
            + _buildMultiDayReports("metaxy.org", 14)
        )
        reps.append(dict(reps[0]))
        cfg = core.ProjectConfig.fromDict({"project_slug": "hcip"}, domain_project="hcip")
        res = message.DmarcGraduationEvaluator.evaluate(
            reps,
            domains=("haysinnovation.ca", "hq.example.com", "metaxy.org"),
            config=cfg,
            min_days=14,
            min_pass_pct=100.0,
            target_policy="reject",
        )
        self.assertTrue(res["ready"])
        self.assertEqual(res["status"], "READY")
        self.assertEqual(res["duplicates_skipped"], 1)
        self.assertEqual(len(res["domains"]), 3)
        for item in res["domains"]:
            self.assertTrue(item["ready"])
            self.assertTrue(item["first_party"])
            self.assertIsNotNone(item["recommended_dns"])
            self._assertHas("p=reject", item["recommended_dns"]["records"]["dmarc_target"])

    def test_evaluate_blocked(self) -> None:
        """Verify short observation span or alignment failures block graduation."""
        short_reps = _buildMultiDayReports("haysinnovation.ca", 5)
        res_short = message.DmarcGraduationEvaluator.evaluate(
            short_reps, domains=("haysinnovation.ca",), min_days=14
        )
        self.assertFalse(res_short["ready"])
        self.assertIsNone(res_short["domains"][0]["recommended_dns"])
        self._assertHas("below minimum 14d", " ".join(res_short["domains"][0]["blockers"]))

        failing_rows = [
            {
                "source_ip": "198.51.100.44",
                "count": 2,
                "disposition": "none",
                "dkim_aligned": False,
                "spf_aligned": False,
                "dmarc_pass": False,
                "header_from": "hq.example.com",
                "envelope_from": "hq.example.com",
                "dkim_auth": [],
                "spf_auth": [{"domain": "hq.example.com", "result": "fail"}],
            }
        ]
        fail_reps = _buildMultiDayReports("hq.example.com", 14, records=failing_rows)
        res_fail = message.DmarcGraduationEvaluator.evaluate(
            fail_reps, domains=("hq.example.com",), min_days=14, min_pass_pct=100.0
        )
        self.assertFalse(res_fail["ready"])
        self._assertHas(
            "below threshold", " ".join(res_fail["domains"][0]["blockers"])
        )

    def test_renderReport(self) -> None:
        """Verify <= 80-column ASCII width and zero backticks for ready & blocked."""
        reps = _buildMultiDayReports("haysinnovation.ca", 14) + _buildMultiDayReports(
            "metaxy.org", 3
        )
        res = message.DmarcGraduationEvaluator.evaluate(
            reps, domains=("haysinnovation.ca", "metaxy.org"), min_days=14
        )
        rendered = message.DmarcGraduationEvaluator.renderReport(res)
        self._assertHas("DMARC GRADUATION", rendered)
        self._assertHas("DNS UPGRADE LINES (haysinnovation.ca):", rendered)
        self._assertHas("BLOCKERS (metaxy.org):", rendered)
        self._assertHas("p=quarantine", rendered)
        self.assertTrue("\x60" not in rendered)
        for line in rendered.splitlines():
            self.assertLessEqual(
                len(line),
                80,
                f"Line exceeded 80 cols ({len(line)}): {line!r}",
            )


if __name__ == "__main__":
    unittest.main()
