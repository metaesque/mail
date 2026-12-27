"""Unit tests for mxy.mail.dispatch.CallWorkflow."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import dispatch  # CallWorkflow
from mxy.mail import status  # QuoteClassifier


def _makeWorkflow(root: Path) -> dispatch.CallWorkflow:
    """Create Paths, StateStore, and CallWorkflow inside TempDir."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Microgrid",
                "gmail_user": "alex@example.com",
            }
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project="demo")
    store = core.StateStore(paths, config=cfg)
    return dispatch.CallWorkflow(paths, store, config=cfg)


def _sampleRecords() -> list:
    """Return P0 bounced, P1 portal, and P2 stalled vendor records."""
    return [
        {
            "key": "01_CHP__stalled",
            "rfq_id": "01_CHP",
            "vendor_slug": "StalledCo",
            "vendor_name": "Stalled Engines",
            "sender_company": "Acme Ag-Energy Corp.",
            "category_title": "CHP Generators",
            "configured_emails": ["sales@stalled.test"],
            "phones": "403-555-0101",
        },
        {
            "key": "01_CHP__portal",
            "rfq_id": "01_CHP",
            "vendor_slug": "PortalCo",
            "vendor_name": "Portal Switchgear",
            "sender_company": "Acme Ag-Energy Corp.",
            "category_title": "MV Switchgear",
            "configured_emails": [],
            "phones": "403-555-0102",
        },
        {
            "key": "01_CHP__bounced",
            "rfq_id": "01_CHP",
            "vendor_slug": "BouncedCo",
            "vendor_name": "Bounced Turbines",
            "sender_company": "Acme Ag-Energy Corp.",
            "category_title": "Gas Turbines",
            "configured_emails": ["dead@bounced.test"],
            "phones": "403-555-0103",
        },
    ]


class TestCallWorkflow(unittest.TestCase):
    """Verify call queue priority, URLs, OPSEC scripts, and stepper."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_gmailThreadUrl(self) -> None:
        """Verify hex thread ID, RFC822 Message-ID, and fallback URLs."""
        cls = dispatch.CallWorkflow
        rec = {"rfq_ref_id": "DEMO-01", "vendor_name": "Acme"}
        self._assertHas(
            "#all/ff",
            cls.gmailThreadUrl(rec, {"gm_thrids": ["255"]}, "alex@example.com"),
        )
        msg_state = {
            "messages": {
                "1": {
                    "message_id": "<m1@acme.test>",
                    "direction": "WADE_OUTBOUND",
                    "timestamp": 10.0,
                }
            }
        }
        self._assertHas(
            "rfc822msgid%3Am1%40acme.test",
            cls.gmailThreadUrl(rec, msg_state, "alex@example.com"),
        )
        self._assertHas(
            "DEMO-01", cls.gmailThreadUrl(rec, {}, "alex@example.com")
        )

    def test_callScript(self) -> None:
        """Verify spoken scripts across P0, P1, P2, and outreach modes."""
        with tempfile.TemporaryDirectory() as tmp:
            wf = _makeWorkflow(Path(tmp).resolve())
            recs = _sampleRecords()
            self._assertHas("Acme Ag-Energy Corp.", wf.opsecBanner(recs[0]))

            s_p0 = wf.callScript(
                recs[2], "P0_BOUNCED", {}, {"dead@bounced.test": "550"}, []
            )
            self._assertHas("bounced", s_p0)
            s_p1 = wf.callScript(recs[1], "P1_PORTAL_PHONE", {}, {}, [])
            self._assertHas("handles initial inquiries by phone", s_p1)
            s_p2 = wf.callScript(
                recs[0],
                "P2_STALLED",
                {"last_touch_date": "2026-12-01 09:00"},
                {},
                ["sales@stalled.test"],
            )
            self._assertHas("2026-12-01", s_p2)

            out_rec = {
                "key": "person__dana",
                "vendor_name": "Dana Lee",
                "mode": "outreach",
                "is_contact_shard": True,
                "category_title": "Advisor Check-in",
            }
            self._assertHas(
                "15 minutes to connect",
                wf.callScript(out_rec, "P2_STALLED", {}, {}, []),
            )

    def test_buildQueue(self) -> None:
        """Verify P0 -> P1 -> P2 call queue ordering and formatting."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            wf = _makeWorkflow(root)
            recs = _sampleRecords()
            now_ts = status.QuoteClassifier.parseDateTs("2026-12-08 12:00:00")
            out_ts = status.QuoteClassifier.parseDateTs("2026-12-01 08:00:00")
            state: dict = {"threads": {}, "sent": {}}

            t_stalled = core.StateStore.initThreadState(state, recs[0])
            t_stalled["status"] = "SENT_WAITING"
            t_stalled["delivered_emails"] = ["sales@stalled.test"]
            t_stalled["messages"] = {
                "1": {
                    "direction": "WADE_OUTBOUND",
                    "timestamp": out_ts,
                    "date": "2026-12-01 08:00",
                }
            }
            t_bounced = core.StateStore.initThreadState(state, recs[2])
            t_bounced["status"] = "BOUNCED_UNREACHED"
            t_bounced["bounced_emails"] = {"dead@bounced.test": "550"}

            queue = wf.buildQueue(
                recs,
                state,
                {"quotes": {}},
                stalled_days=5,
                now_ts=now_ts,
                thread_summaries={"summaries": {}},
            )
            self.assertEqual(
                [item["call_tier"] for item in queue],
                ["P0_BOUNCED", "P1_PORTAL_PHONE", "P2_STALLED"],
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                printed = wf.printQueue(
                    recs,
                    state,
                    {"quotes": {}},
                    limit=2,
                    now_ts=now_ts,
                    thread_summaries={"summaries": {}},
                )
            self.assertEqual(len(printed), 2)
            self._assertHas("PRIORITIZED PHONE CALL QUEUE", buf.getvalue())
            self._assertHas("CALL QUEUE CLEAR", wf.formatQueue([]))

    def test_runInteractive(self) -> None:
        """Verify interactive stepper opens browser, updates email, and logs."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            wf = _makeWorkflow(root)
            wf.paths.vendorsJsonPath.write_text(
                json.dumps(
                    [
                        {
                            "rfq_id": "01_CHP",
                            "vendors": [
                                {
                                    "vendor_slug": "BouncedCo",
                                    "vendor_name": "Bounced Turbines",
                                    "to_emails": "dead@bounced.test",
                                }
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            rec = _sampleRecords()[2]
            state: dict = {"threads": {}}
            t_b = core.StateStore.initThreadState(state, rec)
            t_b["status"] = "BOUNCED_UNREACHED"
            t_b["bounced_emails"] = {"dead@bounced.test": "550"}
            queue = wf.buildQueue(
                [rec], state, {"quotes": {}}, thread_summaries={"summaries": {}}
            )
            opened: list = []
            answers = iter(
                [
                    "g",
                    "",
                    "est@bounced.test",
                    "dead@bounced.test",
                    "",
                    "Spoke with estimator; sending quote Friday",
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cnt = wf.runInteractive(
                    queue,
                    input_fn=lambda _p: next(answers),
                    open_gmail=True,
                    browser_open_fn=opened.append,
                )
            self.assertEqual(cnt, 1)
            self.assertEqual(len(opened), 2)
            calls_dir = wf.paths.vendorThreadsDir / rec["key"] / "calls"
            logs = list(calls_dir.glob("log_*.md"))
            self.assertEqual(len(logs), 1)
            self._assertHas(
                "est@bounced.test", logs[0].read_text(encoding="utf-8")
            )


if __name__ == "__main__":
    unittest.main()
