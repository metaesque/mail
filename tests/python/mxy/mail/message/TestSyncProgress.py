"""Unit tests for mxy.mail.message.SyncProgress ProgressTable and receipts."""

import io
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # SyncProgress


class TestSyncProgress(unittest.TestCase):
    """Verify eager ProgressTable rendering, '$' truncation, and Output paths."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    @staticmethod
    def _buildProgress(
        root: Path, buf: io.StringIO, quiet: bool = False
    ) -> tuple[core.Paths, message.SyncProgress]:
        """Create isolated Paths, ProjectConfig, and injected SyncProgress."""
        paths = core.Paths(projects_root=root, domain_project="hcip")
        paths.ensureDirs()
        cfg = core.ProjectConfig.fromDict(
            {"project_slug": "hcip", "report_title": "HCIP"},
            domain_project="hcip",
        )
        now = [100.0]

        def _clock() -> float:
            now[0] += 1.0
            return now[0]

        prog = message.SyncProgress(
            paths, cfg, stream=buf, clock=_clock, quiet=quiet
        )
        return paths, prog

    def test_startDownloadTable(self) -> None:
        """Verify download ProgressTable flushes eager header and UID rows."""
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            _, prog = self._buildProgress(Path(tmp).resolve(), buf)
            tbl = prog.startDownloadTable(total=2, every=1)
            self._assertHas("Downloading missing IMAP UIDs (2 total)", buf.getvalue())
            self._assertHas("UID", buf.getvalue())
            tbl.step(uid="101", state="parsed")
            tbl.step(uid="102", state="skipped")
            rendered = buf.getvalue()
            self._assertHas("101", rendered)
            self._assertHas("parsed", rendered)
            self._assertHas("skipped", rendered)

    def test_startThreadTable(self) -> None:
        """Verify thread ProgressTable suppresses output when quiet=True."""
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            _, prog = self._buildProgress(Path(tmp).resolve(), buf, quiet=True)
            tbl = prog.startThreadTable(total=3)
            self.assertFalse(tbl.step(key="01_CHP__Finning", status="OK", detail="x"))
            self.assertEqual(buf.getvalue(), "")

    def test_recordThread(self) -> None:
        """Verify recordThread formats statuses and truncates oversized cells."""
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            _, prog = self._buildProgress(Path(tmp).resolve(), buf)
            tbl = prog.startThreadTable(total=2, every=1)
            long_key = "01_CHP__Extremely_Long_Counterparty_Key_Exceeding_Width"
            prog.recordThread(
                tbl,
                {"key": long_key, "vendor_name": "Finning Canada"},
                {"status": "VENDOR_REPLIED_ACTION_NEEDED", "bounced_emails": {}},
                [],
            )
            prog.recordThread(
                tbl,
                {"key": "02_BOP__Acme", "vendor_name": "Acme Corp"},
                {
                    "status": "BOUNCED_UNREACHED",
                    "bounced_emails": {"bad@acme.test": "550"},
                },
                [],
            )
            rendered = buf.getvalue()
            self._assertHas("Syncing counterparty threads (2 total)", rendered)
            self._assertHas("ACTION NEEDED", rendered)
            self._assertHas("BOUNCED UNREACHED", rendered)
            self._assertHas("$", rendered)

    def test_emitReceipts_idle(self) -> None:
        """Verify idle emitReceipts prints workspace-relative Output paths."""
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            _, prog = self._buildProgress(Path(tmp).resolve(), buf)
            emitted = prog.emitReceipts([], [], elapsed=0.4)
            rendered = buf.getvalue()
            self._assertHas("Zero un-drafted threads awaiting reply.", rendered)
            self._assertHas("Output: hcip/data/mail/STATUS_DASHBOARD.md", rendered)
            self._assertHas("Output: hcip/data/mail/BOUNCE_REPORT.md", rendered)
            self.assertTrue(
                "hcip/data/mail/STATUS_DASHBOARD.md" in emitted
            )

    def test_emitReceipts_actionable(self) -> None:
        """Verify actionable emitReceipts emits prompt Output and PDF warnings."""
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            paths, prog = self._buildProgress(Path(tmp).resolve(), buf)
            paths.pendingPromptPath.write_text("# Prompt\n", encoding="utf-8")
            arch_p = paths.promptsArchiveDir / "draft_prompt_bundle_20261217.md"
            arch_p.write_text("# Archive\n", encoding="utf-8")
            emitted = prog.emitReceipts(
                [({"key": "01_CHP__Finning"}, [], [], [])],
                ["01_CHP__Finning -> scan.pdf"],
                elapsed=1.2,
                copy_clipboard=False,
            )
            rendered = buf.getvalue()
            self._assertHas("Output: hcip/data/mail/PENDING_DRAFT_PROMPT.md", rendered)
            self._assertHas("draft_prompt_bundle_20261217.md", rendered)
            self._assertHas("1 SCANNED PDF(S) HAD ZERO EXTRACTABLE TEXT", rendered)
            self._assertHas("01_CHP__Finning -> scan.pdf", rendered)
            self.assertEqual(emitted[0], "hcip/data/mail/PENDING_DRAFT_PROMPT.md")

    def test_emitReceipts_clipboard(self) -> None:
        """Verify emitReceipts routes clipboard copy through injected runner."""
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            cfg = core.ProjectConfig.fromDict(
                {"project_slug": "hcip", "report_title": "HCIP"},
                domain_project="hcip",
            )
            paths.pendingPromptPath.write_text(
                "# Prompt Body\n", encoding="utf-8"
            )
            seen: list = []

            def _fakeRun(cmd, **kwargs) -> None:
                seen.append((list(cmd), kwargs.get("input")))

            prog = message.SyncProgress(
                paths,
                cfg,
                stream=buf,
                cmd_runner=_fakeRun,
                which_fn=lambda name: "/usr/bin/pbcopy"
                if name == "pbcopy"
                else None,
            )
            prog.emitReceipts(
                [({"key": "01_CHP__Finning"}, [], [], [])],
                [],
                elapsed=0.5,
                copy_clipboard=True,
            )
            self.assertEqual(seen, [(["pbcopy"], "# Prompt Body\n")])
            self._assertHas("Copied PENDING_DRAFT_PROMPT.md", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
