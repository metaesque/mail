"""Unit tests for mxy.mail.status.SummaryStore."""

"""Unit tests for mxy.mail.status.SummaryStore."""

import inspect
import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import status  # SummaryStore

CUR = "\x24"


def _makePaths(root: Path, slug: str = "demo") -> core.Paths:
    """Create isolated workspace Paths rooted inside TemporaryDirectory."""
    rfq_dir = root / slug / "data" / "mail"
    rfq_dir.mkdir(parents=True, exist_ok=True)
    (root / "mail" / "data").mkdir(parents=True, exist_ok=True)
    cfg_path = rfq_dir / "rfq_config.json"
    if not cfg_path.exists():
        cfg_path.write_text(
            json.dumps(
                {
                    "domain_project": slug,
                    "report_title": "Demo Initiative",
                    "subject_prefix": "[DEMO]",
                    "gmail_user": "alex@example.com",
                    "forbidden_outbound_substrings": ["secret_gpu"],
                }
            ),
            encoding="utf-8",
        )
    sig = inspect.signature(core.Paths)
    kwargs = {}
    for name in sig.parameters:
        if name in ("domain_project", "project", "project_slug", "slug"):
            kwargs[name] = slug
        elif name in ("projects_root", "workspace_root"):
            kwargs[name] = root
        elif name in ("rfq_root", "engine_root"):
            kwargs[name] = root / "mail"
    return core.Paths(**kwargs)


class TestSummaryStore(unittest.TestCase):
    """Verify running summary persistence, causality clamp, and windowing."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_save(self) -> None:
        """Verify atomic save and load round-trip with summary.md sync."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            store = status.SummaryStore(paths)
            self.assertEqual(
                store.load(), {"last_updated": None, "summaries": {}}
            )

            payload = {
                "summaries": {
                    "RFQ-01__Acme": {
                        "rfq_key": "RFQ-01__Acme",
                        "status_headline": "Quoted 2-MW package",
                    }
                }
            }
            out_p = store.save(payload, now_str="2026-12-07 09:00:00")
            self.assertEqual(out_p, paths.thread_summaries_path)
            self.assertTrue(paths.summaryMdPath("RFQ-01__Acme").is_file())
            loaded = store.load()
            self.assertEqual(loaded["last_updated"], "2026-12-07 09:00:00")
            self.assertEqual(
                loaded["summaries"]["RFQ-01__Acme"]["status_headline"],
                "Quoted 2-MW package",
            )

    def test_writeSummaryMd(self) -> None:
        """Verify backtick-free summary.md sync and fallback hydration."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            store = status.SummaryStore(paths)
            key = "01_CHP__Finning"
            payload = {
                "summaries": {
                    key: {
                        "rfq_key": key,
                        "status_headline": "Quoted \x602x 2MW\x60 gas gensets",
                        "confirmed_facts": ["CSA approved \x60spec\x60"],
                        "quoted_options": [f"{CUR}940k USD FOB"],
                        "rejected_scope": ["Switchgear installation"],
                        "open_questions": ["Confirm Q3 slot"],
                        "through_message_id": "<m2@finning.com>",
                        "incremental_hops": 2,
                    }
                }
            }
            store.save(payload, now_str="2026-12-09 10:15:00")
            md_p = paths.summaryMdPath(key)
            self.assertTrue(md_p.is_file())
            md_txt = md_p.read_text(encoding="utf-8")
            self.assertTrue(
                "\x60" not in md_txt,
                f"Unexpected inline backtick in summary.md ({len(md_txt)}B)",
            )
            self._assertHas("# Executive Summary: 01_CHP__Finning", md_txt)
            self._assertHas("Quoted '2x 2MW' gas gensets", md_txt)
            self._assertHas("CSA approved 'spec'", md_txt)

            paths.thread_summaries_path.unlink()
            fallback = store.load()
            self.assertEqual(fallback["last_updated"], "2026-12-09 10:15:00")
            hydrated = fallback["summaries"][key]
            self.assertEqual(
                hydrated["status_headline"], "Quoted '2x 2MW' gas gensets"
            )
            self.assertEqual(
                hydrated["through_message_id"], "<m2@finning.com>"
            )
            self.assertEqual(hydrated["incremental_hops"], 2)
            self.assertEqual(
                hydrated["confirmed_facts"], ["CSA approved 'spec'"]
            )
            self.assertEqual(hydrated["open_questions"], ["Confirm Q3 slot"])

    def test_normalizeInput(self) -> None:
        """Verify list-shaped and dict-shaped input normalization."""
        cls = status.SummaryStore
        self.assertEqual(cls.normalizeInput(None), [])

        as_list = cls.normalizeInput(
            [{"rfq_key": "K1", "status_headline": "A"}]
        )
        self.assertEqual(as_list[0]["rfq_key"], "K1")

        as_dict = cls.normalizeInput({"K2": {"status_headline": "B"}})
        self.assertEqual(as_dict[0]["rfq_key"], "K2")

        with self.assertRaises(ValueError):
            cls.normalizeInput("bad")
        with self.assertRaises(ValueError):
            cls.normalizeInput(["not_a_dict"])

    def test_validateEntry(self) -> None:
        """Verify 5-field validation, list deduplication, and OPSEC gates."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            cfg = core.ProjectConfig.load(
                paths.config_path, domain_project=paths.domain_project
            )
            norm = status.SummaryStore.validateEntry(
                {
                    "rfq_key": "RFQ-01__Acme",
                    "status_headline": " Preliminary switchgear budget ",
                    "confirmed_facts": ["CSA approved", "CSA approved", " "],
                    "quoted_options": [f"{CUR}240k CAD FOB"],
                    "through_message_id": "<m1@acme.test>",
                    "incremental_hops": 2,
                },
                config=cfg,
            )
            self.assertEqual(
                norm["status_headline"], "Preliminary switchgear budget"
            )
            self.assertEqual(norm["confirmed_facts"], ["CSA approved"])
            self.assertEqual(norm["incremental_hops"], 2)

            with self.assertRaises(ValueError):
                status.SummaryStore.validateEntry(
                    {
                        "rfq_key": "RFQ-01__Acme",
                        "status_headline": "Leaks secret_gpu term",
                    },
                    config=cfg,
                )
            with self.assertRaises(ValueError):
                status.SummaryStore.validateEntry(
                    {
                        "rfq_key": "RFQ-01__Acme",
                        "status_headline": "Bad hops",
                        "incremental_hops": True,
                    }
                )

    def test_realMessages(self) -> None:
        """Verify realMessages excludes bounces/OOO and sorts by timestamp."""
        msgs = [
            {
                "message_id": "<m2@acme.test>",
                "direction": "VENDOR_INBOUND",
                "timestamp": 200.0,
            },
            {
                "message_id": "<dsn@acme.test>",
                "direction": "BOUNCE_DSN",
                "timestamp": 150.0,
            },
            {
                "message_id": "<ooo@acme.test>",
                "direction": "VENDOR_OOO",
                "timestamp": 175.0,
            },
            {
                "message_id": "<m1@acme.test>",
                "direction": "WADE_OUTBOUND",
                "timestamp": 100.0,
            },
        ]
        real = status.SummaryStore.realMessages(msgs)
        self.assertEqual(
            [m["message_id"] for m in real],
            ["<m1@acme.test>", "<m2@acme.test>"],
        )

    def test_resolveWindow(self) -> None:
        """Verify cold-start, incremental delta slicing, and 5-hop reset."""
        cls = status.SummaryStore
        msgs = [
            {
                "message_id": "<m1@acme.test>",
                "direction": "WADE_OUTBOUND",
                "timestamp": 100.0,
            },
            {
                "message_id": "<m2@acme.test>",
                "direction": "VENDOR_INBOUND",
                "timestamp": 200.0,
            },
            {
                "message_id": "<m3@acme.test>",
                "direction": "VENDOR_INBOUND",
                "timestamp": 300.0,
            },
        ]

        cold = cls.resolveWindow(None, msgs)
        self.assertEqual(cold["mode"], "full")
        self.assertEqual(len(cold["messages_for_prompt"]), 3)

        saved = {
            "status_headline": "Initial outreach sent",
            "through_message_id": "<m1@acme.test>",
            "incremental_hops": 2,
        }
        inc = cls.resolveWindow(saved, msgs)
        self.assertEqual(inc["mode"], "incremental")
        self.assertEqual(
            [m["message_id"] for m in inc["messages_for_prompt"]],
            ["<m2@acme.test>", "<m3@acme.test>"],
        )

        drifted = dict(saved, incremental_hops=5)
        full_drift = cls.resolveWindow(drifted, msgs)
        self.assertEqual(full_drift["mode"], "full")
        self._assertHas("drift_guard", full_drift["reason"])

    def test_mergeSummaries(self) -> None:
        """Verify mergeSummaries clamps anchor to synced IDs and tracks hops."""
        store_payload: dict = {"summaries": {}}
        state = {
            "threads": {
                "K1": {
                    "messages": {
                        "1": {
                            "message_id": "<m1@acme.test>",
                            "direction": "WADE_OUTBOUND",
                            "timestamp": 10.0,
                        },
                        "2": {
                            "message_id": "<m2@acme.test>",
                            "direction": "VENDOR_INBOUND",
                            "timestamp": 20.0,
                        },
                    }
                }
            },
            "last_prompt_modes": {"K1": "full"},
            "last_prompt_anchors": {"K1": "<m1@acme.test>"},
        }
        cnt = status.SummaryStore.mergeSummaries(
            store_payload,
            [
                {
                    "rfq_key": "K1",
                    "status_headline": "First reply received",
                    "through_message_id": "<hallucinated@acme.test>",
                }
            ],
            state,
            now_str="2026-12-07 09:10:00",
        )
        self.assertEqual(cnt, 1)
        s1 = store_payload["summaries"]["K1"]
        self.assertEqual(s1["through_message_id"], "<m1@acme.test>")
        self.assertEqual(s1["incremental_hops"], 0)

        state["last_prompt_modes"]["K1"] = "incremental"
        state["last_prompt_anchors"]["K1"] = "<unseen@acme.test>"
        status.SummaryStore.mergeSummaries(
            store_payload,
            [{"rfq_key": "K1", "status_headline": "Second reply merged"}],
            state,
            now_str="2026-12-07 09:15:00",
        )
        s2 = store_payload["summaries"]["K1"]
        self.assertEqual(s2["through_message_id"], "<m2@acme.test>")
        self.assertEqual(s2["incremental_hops"], 1)

    def test_formatPromptLines(self) -> None:
        """Verify prompt Markdown block and compact CLI brief formatting."""
        headline = f"Quoted {CUR}240k CAD with 14-week lead"
        opt_base = f"{CUR}240k Base"
        opt_red = f"{CUR}265k Redundant"
        entry = {
            "status_headline": headline,
            "through_message_id": "<m2@acme.test>",
            "updated_at": "2026-12-07 09:15:00",
            "incremental_hops": 1,
            "confirmed_facts": ["14-week lead"],
            "quoted_options": [opt_base, opt_red],
            "open_questions": ["Confirm seismic rating"],
        }
        p_lines = status.SummaryStore.formatPromptLines(
            entry, {"mode": "incremental"}
        )
        joined_p = "\n".join(p_lines)
        self._assertHas("RUNNING THREAD SUMMARY", joined_p)
        self._assertHas(headline, joined_p)

        b_lines = status.SummaryStore.formatBriefLines(entry)
        joined_b = "\n".join(b_lines)
        self._assertHas("Thread Summary    :", joined_b)
        self._assertHas(f"{opt_base} | {opt_red}", joined_b)
        self._assertHas("Confirm seismic rating", joined_b)

    def test_load(self) -> None:
        """Verify legacy Layer-A promotion and analysis.md Section 1 fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            store = status.SummaryStore(paths)
            key = "01_CHP__Finning"
            sum_p = paths.summaryMdPath(key)
            sum_p.parent.mkdir(parents=True, exist_ok=True)
            sum_p.write_text(
                "# Finning Layer-A Synthesis\n"
                "- **layer_a_epoch:** 1\n"
                "- **updated_at:** 2026-12-09 11:00:00\n\n"
                "## 1. Executive Summary\n"
                "* Proposed 2x 2MW natural gas units FOB Alberta.\n\n"
                "[RECORDS_JSONL]\n"
                + json.dumps(
                    {
                        "kind": "QUOTE",
                        "price": f"{CUR}940,000 USD",
                        "summary": "Base CHP package",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "FACT",
                        "summary": "24-week factory lead time",
                    }
                )
                + "\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            loaded = store.load()
            self.assertFalse(sum_p.exists())
            self.assertTrue(paths.analysisPath(key).is_file())
            hydrated = loaded["summaries"][key]
            self._assertHas("2x 2MW natural gas units", hydrated["status_headline"])
            self.assertTrue(
                "24-week factory lead time" in hydrated["confirmed_facts"]
            )
            self.assertEqual(
                hydrated["quoted_options"],
                [f"{CUR}940,000 USD - Base CHP package"],
            )

            key_two = "02_BESS__Tesla"
            sum_two = paths.summaryMdPath(key_two)
            sum_two.parent.mkdir(parents=True, exist_ok=True)
            sum_two.write_text(
                "# Legacy Layer-A\n- layer_a_epoch: 1\n\n## 1. Executive Summary\n* Old Layer-A.\n",
                encoding="utf-8",
            )
            store.writeSummaryMd(
                key_two,
                {
                    "rfq_key": key_two,
                    "status_headline": "New 5-minute Layer-B brief",
                },
                now_str="2026-12-09 13:00:00",
            )
            self.assertTrue(paths.analysisPath(key_two).is_file())
            self._assertHas(
                "Old Layer-A.",
                paths.analysisPath(key_two).read_text(encoding="utf-8"),
            )
            self._assertHas(
                "New 5-minute Layer-B brief",
                sum_two.read_text(encoding="utf-8"),
            )

    def test_readAnalysisFacts(self) -> None:
        """Verify 9-Kind FACT/QUOTE reads and newer summary.md sync resolution."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            store = status.SummaryStore(paths)
            key = "01_CHP__Finning"
            ana_p = paths.analysisPath(key)
            ana_p.parent.mkdir(parents=True, exist_ok=True)
            ana_p.write_text(
                "## 1. Executive Summary\n"
                "* Layer-A fallback headline.\n\n"
                "[RECORDS_JSONL]\n"
                + json.dumps(
                    {
                        "kind": "QUOTE",
                        "price": f"{CUR}915,000 USD",
                        "summary": "Revised genset quote",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "FACT",
                        "summary": "Includes acoustic enclosure",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "PERSON",
                        "person": "person__jane_doe",
                        "vis": "trusted",
                        "basis": "direct",
                        "detail": "Senior estimator",
                    }
                )
                + "\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            extracted = store.readAnalysisFacts(key)
            self.assertEqual(len(extracted["records"]), 3)
            self.assertEqual(
                extracted["facts"], ["Includes acoustic enclosure"]
            )
            self.assertEqual(
                extracted["quotes"],
                [f"{CUR}915,000 USD - Revised genset quote"],
            )

            sec1_entry = store.resolveEntry(key, {"summaries": {}})
            assert sec1_entry is not None
            self.assertEqual(
                sec1_entry["status_headline"], "Layer-A fallback headline."
            )

            store.save(
                {
                    "summaries": {
                        key: {
                            "rfq_key": key,
                            "status_headline": "Older JSON brief",
                        }
                    }
                },
                now_str="2026-12-08 09:00:00",
            )
            paths.summaryMdPath(key).write_text(
                "---\n"
                "schema_version: 1\n"
                f'rfq_key: "{key}"\n'
                'updated_at: "2026-12-09 15:30:00"\n'
                "---\n\n"
                f"# Executive Summary: {key}\n\n"
                "* **Status Headline:** Newer Layer-B disk brief\n",
                encoding="utf-8",
            )
            synced = store.load()
            self.assertEqual(
                synced["summaries"][key]["status_headline"],
                "Newer Layer-B disk brief",
            )


if __name__ == "__main__":
    unittest.main()
