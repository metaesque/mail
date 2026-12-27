"""Unit tests for mxy.mail.status.WaveExporter watermark wave packing."""

import argparse
import io
import json
from pathlib import Path
import tempfile
from typing import List, Tuple
from unittest import mock
import unittest

from mxy.mail import cli  # PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import message  # TranscriptCompiler
from mxy.mail import status  # WaveExporter


def _seedCorpusFixture(
    root: Path, slug: str = "hcip"
) -> Tuple[core.Paths, core.ProjectConfig, core.StateStore, List[dict]]:
    """Create isolated campaign Paths, ProjectConfig, StateStore, and records."""
    paths = core.Paths(projects_root=root, domain_project=slug)
    paths.ensureDirs()
    (root / "AGENTS.md").write_text("# Root Agents\n", encoding="utf-8")
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": slug,
                "report_title": "HCIP Sovereign Compute",
                "gmail_user": "wade@hq.example.com",
            }
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project=slug)
    store = core.StateStore(paths, config=cfg)
    recs = [
        {
            "key": "01_CHP__Finning",
            "rfq_id": "01_CHP",
            "vendor_name": "Finning Canada",
            "to": "jane@finning.com",
        },
        {
            "key": "01_CHP__Waterous",
            "rfq_id": "01_CHP",
            "vendor_name": "Waterous Power",
            "to": "rep@waterous.com",
        },
        {
            "key": "01_CHP__Simson",
            "rfq_id": "01_CHP",
            "vendor_name": "Simson Maxwell",
            "to": "sales@simson.com",
        },
    ]
    return paths, cfg, store, recs


class TestWaveExporter(unittest.TestCase):
    """Verify watermark gating, ProgressTable output, and corpus SPRINT specs."""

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

    def test_selectCandidates(self) -> None:
        """Verify watermark gating and eager-header ProgressTable output."""
        auditor = cli.PackageAudit()
        mod_p = auditor.lib_pkg_dir / "status" / "WaveExporter.py"
        self.assertEqual(auditor.inspectImports(mod_p), [])
        self.assertEqual(auditor.inspectClassSpans(mod_p, strict_span=True), [])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store, recs = _seedCorpusFixture(root)
            compiler = message.TranscriptCompiler(paths, config=cfg)
            prog_buf = io.StringIO()
            exporter = status.WaveExporter(
                paths,
                store=store,
                config=cfg,
                stream=prog_buf,
                clock=lambda: 100.0,
            )

            compiler.writeTranscript(
                recs[0],
                emails=[
                    {
                        "message_id": "<f1@hq.example.com>",
                        "direction": "WADE_OUTBOUND",
                        "timestamp": 100.0,
                        "date": "2026-12-08 08:00",
                        "delta_body": "Initial 2MW CHP RFQ scope.",
                    },
                    {
                        "message_id": "<f2@finning.com>",
                        "direction": "VENDOR_INBOUND",
                        "timestamp": 200.0,
                        "date": "2026-12-09 09:00",
                        "delta_body": "Budgetary quote is 940000 USD FOB.",
                    },
                ],
                last_analyzed_node_id="n0001",
            )
            compiler.writeTranscript(
                recs[1],
                emails=[
                    {
                        "message_id": "<w1@hq.example.com>",
                        "direction": "WADE_OUTBOUND",
                        "timestamp": 100.0,
                        "date": "2026-12-08 08:00",
                        "delta_body": "Initial 2MW CHP RFQ scope.",
                    },
                    {
                        "message_id": "<w3@waterous.com>",
                        "direction": "VENDOR_INBOUND",
                        "timestamp": 220.0,
                        "date": "2026-12-09 09:15",
                        "delta_body": "Got it, thanks!",
                    },
                ],
                last_analyzed_node_id="n0001",
            )
            compiler.writeTranscript(
                recs[2],
                emails=[
                    {
                        "message_id": "<s1@googlemail.com>",
                        "direction": "BOUNCE_DSN",
                        "timestamp": 100.0,
                        "date": "2026-12-08 08:00",
                        "delta_body": "550 user unknown",
                    }
                ],
            )

            cands = exporter.selectCandidates(recs)
            self.assertEqual([c["rfq_key"] for c in cands], ["01_CHP__Finning"])
            self.assertEqual(cands[0]["last_substantive_node_id"], "n0002")
            self._assertHas("Scanning RFQ corpus candidates (3 total)", prog_buf.getvalue())
            self._assertHas("queued", prog_buf.getvalue())

            paths.summaryPath("01_CHP__Finning").write_text(
                '---\nlast_analyzed_node_id: "n0002"\n---\n'
                "# Legacy Layer-A\n- **layer_a_epoch:** 1\n",
                encoding="utf-8",
            )
            self.assertEqual(exporter.selectCandidates(recs), [])
            self.assertTrue(paths.analysisPath("01_CHP__Finning").is_file())

    def test_packWaves(self) -> None:
        """Verify <=180KB wave packing, ProgressTable rows, and non-truncation."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store, _ = _seedCorpusFixture(root)
            prog_buf = io.StringIO()
            exporter = status.WaveExporter(
                paths,
                store=store,
                config=cfg,
                stream=prog_buf,
                clock=lambda: 100.0,
            )

            recs: List[dict] = []
            for idx, target_sz in enumerate((45000, 45000, 110000, 192000), 1):
                key = f"01_CHP__Vendor_{idx}"
                recs.append({"key": key, "rfq_id": "01_CHP", "vendor_name": f"Vendor {idx}"})
                tx_p = paths.transcriptPath(key)
                tx_p.parent.mkdir(parents=True, exist_ok=True)
                filler = ("Substantive engineering spec line.\n" * 6000)[:target_sz]
                tx_p.write_text(
                    f'---\nrfq_key: "{key}"\nlast_substantive_node_id: "n0004"\n'
                    f'last_analyzed_node_id: "n0001"\n---\n\n{filler}\nTAIL_MARKER_{idx}\n',
                    encoding="utf-8",
                )

            waves = exporter.packWaves(exporter.selectCandidates(recs))
            self.assertEqual(len(waves), 3)
            self.assertEqual(waves[0]["rfq_keys"], ["01_CHP__Vendor_1", "01_CHP__Vendor_2"])
            self.assertLessEqual(waves[0]["byte_count"], exporter.DEFAULT_MAX_WAVE_BYTES)
            self.assertEqual(waves[1]["rfq_keys"], ["01_CHP__Vendor_3"])
            self.assertEqual(waves[2]["rfq_keys"], ["01_CHP__Vendor_4"])
            self.assertTrue(waves[2]["oversized_single"])
            self._assertHas("TAIL_MARKER_4", waves[2]["content"])
            self._assertHas("Packing RFQ corpus waves (4 total)", prog_buf.getvalue())

    def test_buildSprintSpec(self) -> None:
        """Verify pre-seeded kind='corpus' SPRINT hooks, paths, and bounds."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store, recs = _seedCorpusFixture(root)
            exporter = status.WaveExporter(
                paths, store=store, config=cfg, quiet=True
            )

            key = recs[0]["key"]
            tx_p = paths.transcriptPath(key)
            tx_p.parent.mkdir(parents=True, exist_ok=True)
            tx_p.write_text(
                f'---\nrfq_key: "{key}"\nlast_substantive_node_id: "n0005"\n'
                'last_analyzed_node_id: "n0002"\n---\n\nQuoted 940k USD genset.\n',
                encoding="utf-8",
            )

            res = exporter.exportCorpus(recs, gear="MED")
            self.assertEqual(res["status"], "exported")
            self.assertEqual(res["wave_count"], 1)
            self.assertEqual(res["batch_count"], 2)
            self.assertTrue(paths.conversationPath(key).is_file())

            spec = json.loads(res["output_path"].read_text(encoding="utf-8"))
            self.assertEqual(spec["kind"], "corpus")
            self.assertTrue(spec["data_only"])
            self.assertEqual(spec["max_discovery_turns"], 0)
            self.assertLessEqual(len(spec["sprint_id"]), 16)
            self.assertTrue("hcip/data/mail/corpus_waves/wave_01.md" in spec["context_files"])

            b_a, b_b = spec["batches"]
            self.assertEqual(b_a["post_batch_hook"], "corpus_layer_a")
            self.assertFalse(b_a["run_tests"])
            self.assertLessEqual(len(b_a["prompt"]), 800)
            self._assertLacks("\x60", b_a["prompt"])
            self.assertEqual(b_b["post_batch_hook"], "corpus_layer_b")
            self._assertLacks("\x60", b_b["prompt"])
            self.assertEqual(spec["manual_actions"][0]["command"], "make -C rfq stitch-hcip")

    def test_dispatchCli(self) -> None:
        """Verify CLI subcommand registration and workspace-relative receipts."""
        vflags = {"--only"}
        cmds = status.WaveExporter.syncCliFlags(("status",), vflags)
        self.assertEqual(cmds, ("status", "export-corpus"))
        self.assertTrue("--max-wave-bytes" in vflags)

        def _shared() -> argparse.ArgumentParser:
            return argparse.ArgumentParser(add_help=False)

        parser = argparse.ArgumentParser(prog="rfq hcip")
        sub = parser.add_subparsers(dest="subcommand")
        status.WaveExporter.registerCli(sub, _shared, argparse.RawDescriptionHelpFormatter)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store, recs = _seedCorpusFixture(root)
            key = recs[0]["key"]
            tx_p = paths.transcriptPath(key)
            tx_p.parent.mkdir(parents=True, exist_ok=True)
            tx_p.write_text(
                f'---\nrfq_key: "{key}"\nlast_substantive_node_id: "n0003"\n'
                'last_analyzed_node_id: "n0001"\n---\n\nSubstantive proposal.\n',
                encoding="utf-8",
            )

            st_buf = io.StringIO()
            with mock.patch("sys.stdout", st_buf):
                status.WaveExporter.dispatchCli(
                    parser.parse_args(["export-corpus", "--stitch-only"]),
                    paths, cfg, store, recs, {},
                )
            self._assertHas("Output: hcip/data/mail/vendor_threads", st_buf.getvalue())

            exp_buf = io.StringIO()
            with mock.patch("sys.stdout", exp_buf):
                status.WaveExporter.dispatchCli(
                    parser.parse_args(["export-corpus", "--gear", "HIGH"]),
                    paths, cfg, store, recs, {},
                )
            self._assertHas("Output: hcip/data/mail/pending_corpus_sprint.json", exp_buf.getvalue())

            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as ctx_err:
                    status.WaveExporter.dispatchCli(
                        parser.parse_args(["export-corpus", "--gear", "INVALID"]),
                        paths, cfg, store, recs, {},
                    )
            self.assertEqual(ctx_err.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
