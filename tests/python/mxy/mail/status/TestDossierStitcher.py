"""Unit tests for mxy.mail.status.DossierStitcher 5-file synthesis stitcher."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths
from mxy.mail import status  # DossierStitcher

CUR = "\x24"


class TestDossierStitcher(unittest.TestCase):
    """Verify legacy Layer-A promotion, RECORDS_JSONL, freshness, and stitch."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def _assertLacks(self, needle: str, buf: str) -> None:
        """Assert needle is absent from buf with bounded head diagnostics."""
        self.assertTrue(
            needle not in buf,
            f"Unexpected {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_isLegacyLayerA(self) -> None:
        """Verify Layer-A marker detection and zero-backtick normalization."""
        cls = status.DossierStitcher
        self.assertTrue(isinstance(cls, type))
        self.assertEqual(
            cls.sanitizeText("Quoted \x602MW\x60 unit\r\nok"),
            "Quoted '2MW' unit\nok",
        )
        self.assertFalse(
            cls.isLegacyLayerA("# Executive Summary\n* **Status Headline:** Ok")
        )
        self.assertTrue(
            cls.isLegacyLayerA("# Synthesis\n- **layer_a_epoch:** 1\n")
        )
        self.assertTrue(
            cls.isLegacyLayerA("[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]")
        )

    def test_promoteLegacy(self) -> None:
        """Verify legacy Layer-A summary.md promotion and conflict backup."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            stitcher = status.DossierStitcher(paths)
            key = "01_CHP__Finning"

            self.assertEqual(stitcher.promoteLegacy(key)["action"], "none")

            sum_p = paths.summaryPath(key)
            ana_p = paths.analysisPath(key)
            sum_p.parent.mkdir(parents=True, exist_ok=True)
            sum_p.write_text(
                "# Executive Summary: 01_CHP__Finning\n"
                "* **Status Headline:** Brief\n",
                encoding="utf-8",
            )
            res_b = stitcher.promoteLegacy(key)
            self.assertFalse(res_b["promoted"])
            self.assertEqual(res_b["action"], "summary_is_layer_b")
            self.assertTrue(sum_p.is_file())
            self.assertFalse(ana_p.exists())

            legacy_body = (
                "# Finning Layer-A Analysis\n"
                "- **layer_a_epoch:** 1\n\n"
                "## 1. Executive Summary\n"
                "Quoted 2x 2MW natural gas units.\n\n"
                "[RECORDS_JSONL]\n"
                '{"kind":"FACT","summary":"CSA certified"}\n'
                "[/RECORDS_JSONL]\n"
            )
            sum_p.write_text(legacy_body, encoding="utf-8")
            dry = stitcher.promoteLegacy(key, dry_run=True)
            self.assertEqual(dry["action"], "would_promote")
            self.assertTrue(sum_p.is_file())
            self.assertFalse(ana_p.exists())

            promoted = stitcher.promoteLegacy(key)
            self.assertTrue(promoted["promoted"])
            self.assertEqual(promoted["action"], "promoted")
            self.assertFalse(sum_p.exists())
            self.assertTrue(ana_p.is_file())
            self._assertHas("CSA certified", ana_p.read_text(encoding="utf-8"))

            sum_p.write_text(legacy_body, encoding="utf-8")
            dedup = stitcher.promoteLegacy(key)
            self.assertTrue(dedup["promoted"])
            self.assertEqual(dedup["action"], "deduped_identical")
            self.assertFalse(sum_p.exists())

            ana_p.write_text("# Newer Layer-A v2\n- layer_a_epoch: 2\n", "utf-8")
            sum_p.write_text(legacy_body, encoding="utf-8")
            preserved = stitcher.promoteLegacy(key)
            self.assertFalse(preserved["promoted"])
            self.assertEqual(
                preserved["action"], "preserved_existing_analysis"
            )
            self.assertFalse(sum_p.exists())
            self._assertHas(
                "Newer Layer-A v2", ana_p.read_text(encoding="utf-8")
            )
            self.assertTrue(preserved["backup_path"].is_file())
            self._assertHas(
                "CSA certified",
                preserved["backup_path"].read_text(encoding="utf-8"),
            )

    def test_parseRecordsJsonl(self) -> None:
        """Verify all 9 RECORDS_JSONL kinds parse and DO-NOT-INGEST drops."""
        lines = ["**[RECORDS_JSONL]**"]
        for kind in status.DossierStitcher.RECORD_KINDS:
            lines.append(json.dumps({"kind": kind.lower(), "summary": f"S_{kind}"}))
        lines.extend(
            [
                json.dumps({"kind": "FACT", "summary": "DO-NOT-INGEST rumor"}),
                json.dumps({"kind": "UNKNOWN", "summary": "Ignore unknown"}),
                "not valid json",
                "**[/RECORDS_JSONL]**",
            ]
        )
        parsed = status.DossierStitcher.parseRecordsJsonl("\n".join(lines))
        self.assertEqual(len(parsed), 9)
        self.assertEqual(
            tuple(r["kind"] for r in parsed),
            status.DossierStitcher.RECORD_KINDS,
        )

    def test_parseSection1Brief(self) -> None:
        """Verify Section 1 brief fallback and Layer-A FACT/QUOTE formatting."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            stitcher = status.DossierStitcher(paths)
            key = "01_CHP__Finning"
            ana_p = paths.analysisPath(key)
            ana_p.parent.mkdir(parents=True, exist_ok=True)
            ana_txt = (
                "---\n"
                'rfq_key: "01_CHP__Finning"\n'
                'last_analyzed_node_id: "n0005"\n'
                'updated_at: "2026-12-09 12:00:00"\n'
                "---\n"
                "# Layer-A Synthesis\n"
                "- **layer_a_epoch:** 1\n\n"
                "## 1. Executive Summary\n"
                "* Finning proposed \x602x 2MW\x60 natural gas CHP gensets.\n"
                "* Ex-works delivery to southern Alberta.\n\n"
                "## 2. Technical Breakdown\n"
                "Ignored second section prose.\n\n"
                "[RECORDS_JSONL]\n"
                + json.dumps(
                    {
                        "kind": "QUOTE",
                        "price": f"{CUR}940,000 USD",
                        "summary": "FOB Edmonton \x60base\x60 package",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "FACT",
                        "summary": "24-week factory lead time",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "QA",
                        "question": "Confirm NOx catalyst option?",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "QA",
                        "summary": "Verify winterized enclosure spec?",
                    }
                )
                + "\n[/RECORDS_JSONL]\n"
            )
            ana_p.write_text(ana_txt, encoding="utf-8")

            brief = status.DossierStitcher.parseSection1Brief(ana_txt, key)
            assert brief is not None
            self.assertEqual(
                brief["status_headline"],
                "Finning proposed '2x 2MW' natural gas CHP gensets.",
            )
            self.assertEqual(brief["through_message_id"], "n0005")
            self.assertEqual(brief["updated_at"], "2026-12-09 12:00:00")
            self.assertTrue(
                "24-week factory lead time" in brief["confirmed_facts"]
            )
            self.assertEqual(
                brief["quoted_options"],
                [f"{CUR}940,000 USD - FOB Edmonton 'base' package"],
            )
            self.assertEqual(
                brief["open_questions"],
                [
                    "Confirm NOx catalyst option?",
                    "Verify winterized enclosure spec?",
                ],
            )

            layer_lines = "\n".join(stitcher.formatLayerALines(key))
            self._assertHas("LAYER-A ATTESTED RECORDS", layer_lines)
            self._assertHas("FOB Edmonton 'base' package", layer_lines)
            self._assertHas("24-week factory lead time", layer_lines)
            self._assertLacks("\x60", layer_lines)

    def test_inspectFreshness(self) -> None:
        """Verify numerical node rank comparison across padded and high IDs."""
        cls = status.DossierStitcher
        self.assertEqual(cls.nodeRank(""), 0)
        self.assertEqual(cls.nodeRank("n0009"), 9)
        self.assertEqual(cls.nodeRank("n0010"), 10)
        self.assertGreater(cls.nodeRank("n10"), cls.nodeRank("n0009"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            stitcher = status.DossierStitcher(paths)
            key = "01_CHP__Finning"

            empty = stitcher.inspectFreshness(key)
            self.assertEqual(empty["freshness"], "EMPTY")
            self.assertFalse(empty["needs_synthesis"])

            tx_p = paths.transcriptPath(key)
            tx_p.parent.mkdir(parents=True, exist_ok=True)
            tx_p.write_text(
                "---\n"
                'last_substantive_node_id: "n0010"\n'
                'last_analyzed_node_id: "n0009"\n'
                "---\n# Transcript\n",
                encoding="utf-8",
            )
            stale = stitcher.inspectFreshness(key)
            self.assertEqual(stale["freshness"], "STALE")
            self.assertTrue(stale["needs_synthesis"])
            self.assertEqual(stale["substantive_rank"], 10)
            self.assertEqual(stale["analyzed_rank"], 9)

            paths.analysisPath(key).write_text(
                "# Layer-A\n- **last_analyzed_node_id:** n0010\n",
                encoding="utf-8",
            )
            fresh = stitcher.inspectFreshness(key)
            self.assertEqual(fresh["freshness"], "FRESH")
            self.assertFalse(fresh["needs_synthesis"])
            self.assertEqual(fresh["last_analyzed_node_id"], "n0010")

    def test_stitchDossier(self) -> None:
        """Verify reader-priority conversation.md order, <50ms, zero backticks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            stitcher = status.DossierStitcher(paths)
            key = "01_CHP__Finning"
            v_dir = paths.vendorThreadsDir / key
            v_dir.mkdir(parents=True, exist_ok=True)

            paths.contextPath(key).write_text(
                "Context token \x60CTX_ONE\x60.", encoding="utf-8"
            )
            paths.summaryPath(key).write_text(
                "Summary token \x60SUM_TWO\x60.", encoding="utf-8"
            )
            paths.detailsPath(key).write_text(
                "Details token \x60DET_THREE\x60.", encoding="utf-8"
            )
            paths.analysisPath(key).write_text(
                "Analysis token \x60ANA_FOUR\x60.", encoding="utf-8"
            )
            paths.transcriptPath(key).write_text(
                "Transcript token \x60TX_FIVE\x60.", encoding="utf-8"
            )

            res = stitcher.stitchDossier(key)
            self.assertTrue(res["stitched"])
            self.assertEqual(
                res["included"],
                [
                    "context.md",
                    "summary.md",
                    "details.md",
                    "analysis.md",
                    "transcript.md",
                ],
            )
            self.assertGreaterEqual(res["elapsed_ms"], 0.0)
            self.assertLess(res["elapsed_ms"], 50.0)

            conv_p = paths.conversationPath(key)
            self.assertTrue(conv_p.is_file())
            self.assertFalse(conv_p.is_symlink())
            conv_txt = conv_p.read_text(encoding="utf-8")
            self._assertLacks("\x60", conv_txt)

            positions = [
                conv_txt.find("CTX_ONE"),
                conv_txt.find("SUM_TWO"),
                conv_txt.find("DET_THREE"),
                conv_txt.find("ANA_FOUR"),
                conv_txt.find("TX_FIVE"),
            ]
            self.assertTrue(all(pos >= 0 for pos in positions))
            self.assertEqual(positions, sorted(positions))

            res_two = stitcher.stitchDossier(key)
            self.assertEqual(
                conv_p.read_text(encoding="utf-8"), conv_txt
            )
            self.assertTrue(res_two["stitched"])

    def test_stitchCampaign(self) -> None:
        """Verify stitchCampaign promotes legacy files and replaces symlinks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            stitcher = status.DossierStitcher(paths)
            key = "01_CHP__Finning"

            tx_p = paths.transcriptPath(key)
            tx_p.parent.mkdir(parents=True, exist_ok=True)
            tx_p.write_text("# Transcript Body\n", encoding="utf-8")
            paths.summaryPath(key).write_text(
                "# Legacy Layer-A\n- layer_a_epoch: 1\n",
                encoding="utf-8",
            )
            conv_p = paths.conversationPath(key)
            conv_p.symlink_to(tx_p)
            self.assertTrue(conv_p.is_symlink())

            camp = stitcher.stitchCampaign()
            self.assertEqual(camp["scanned_count"], 1)
            self.assertEqual(camp["stitched_count"], 1)
            self.assertEqual(camp["promoted_count"], 1)
            self.assertTrue(conv_p.is_file())
            self.assertFalse(conv_p.is_symlink())
            self.assertTrue(paths.analysisPath(key).is_file())
            self.assertFalse(paths.summaryPath(key).exists())


if __name__ == "__main__":
    unittest.main()
