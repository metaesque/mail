"""Eager-header ProgressTable loop reporter and Output receipts for mail sync."""

from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable, List, Optional, Sequence, TextIO

from mxy.core import log  # ProgressColumn, ProgressTable
from mxy.mail import core  # Paths, ProjectConfig


class SyncProgress:
    """Renders eager ProgressTable sync loops and workspace Output receipts."""

    def __init__(
        self,
        paths: core.Paths,
        config: core.ProjectConfig,
        stream: Optional[TextIO] = None,
        clock: Optional[Callable[[], float]] = None,
        quiet: bool = False,
        cmd_runner: Optional[Callable[..., Any]] = None,
        which_fn: Optional[Callable[[str], Optional[str]]] = None,
    ) -> None:
        """Bind workspace paths, config, output stream, clock, and seams."""
        self.paths = paths
        self.config = config
        self._stream = stream
        self._clock = clock
        self.quiet = bool(quiet)
        self._cmd_runner = cmd_runner
        self._which_fn = which_fn

    def _write(self, line: str) -> None:
        """Write one newline-terminated line to explicit stream or stdout."""
        if self.quiet:
            return
        target = self._stream if self._stream is not None else sys.stdout
        target.write(f"{line}\n")
        target.flush()

    def startDownloadTable(
        self, total: int, every: Optional[int] = None
    ) -> log.ProgressTable:
        """Create eager-header ProgressTable for downloading missing RFC822 UIDs."""
        cols = [
            log.ProgressColumn("uid", label="UID", width=10, align="left"),
            log.ProgressColumn("state", label="Result", width=18, align="left"),
        ]
        return log.ProgressTable(
            title="Downloading missing IMAP UIDs",
            total=total,
            columns=cols,
            every=every,
            stream=self._stream,
            quiet=self.quiet,
            clock=self._clock,
            eager_header=True,
        )

    def startThreadTable(
        self, total: int, every: Optional[int] = 1
    ) -> log.ProgressTable:
        """Create eager-header ProgressTable for per-counterparty sync passes."""
        cols = [
            log.ProgressColumn("key", label="Counterparty", width=36, align="left"),
            log.ProgressColumn("status", label="Status", width=26, align="left"),
            log.ProgressColumn("detail", label="Detail", width=26, align="left"),
        ]
        return log.ProgressTable(
            title="Syncing counterparty threads",
            total=total,
            columns=cols,
            every=every,
            stream=self._stream,
            quiet=self.quiet,
            clock=self._clock,
            eager_header=True,
        )

    def recordThread(
        self,
        table: log.ProgressTable,
        rec: dict,
        t_state: dict,
        pend_new: Sequence[str],
    ) -> bool:
        """Format counterparty sync state and emit one ProgressTable step row."""
        key = str(rec.get("key") or "")
        st = str(t_state.get("status") or "")
        v_name = str(rec.get("vendor_name") or key)
        b_addrs = ", ".join((t_state.get("bounced_emails") or {}).keys())
        if st == "VENDOR_REPLIED_ACTION_NEEDED":
            lbl, detail = "ACTION NEEDED", v_name
        elif st == "REPLY_DRAFT_STAGED":
            lbl, detail = "REPLY DRAFT STAGED", v_name
        elif st == "EXTERNAL_NO_MATCH":
            lbl, detail = "EXTERNAL NO MATCH", str(rec.get("thread_query") or "")
        elif st == "BOUNCED_REPLACEMENT_QUEUED":
            lbl, detail = "REPLACEMENT QUEUED", ", ".join(pend_new)
        elif st == "BOUNCED_UNREACHED":
            lbl, detail = "BOUNCED UNREACHED", f"Failed: {b_addrs}"
        elif st.startswith("REACHED_OK"):
            lbl, detail = st, f"Old bounce: {b_addrs}"
        else:
            lbl, detail = st, v_name
        return table.step(key=key, status=lbl, detail=detail)

    def _manifestSummary(self) -> str:
        """Return workspace-relative manifest registry summary line when present."""
        manifest_p = self.paths.manifestPath
        if manifest_p is None:
            return ""
        notes = self.paths.manifestNotes()
        specs = self.paths.manifestSpecs()
        return (
            f"  Manifest Registry     : {self.paths.formatRel(manifest_p)} "
            f"({len(notes)} note(s), {len(specs)} spec(s))"
        )

    def _emitLedgerReceipts(self) -> List[str]:
        """Emit workspace-relative Output lines for dashboard, ledgers, and state."""
        fmt = self.paths.formatRel
        items = [
            ("Status Dashboard", self.paths.dashboardPath),
            ("Bounce Report", self.paths.bounceReportPath),
            ("Quotes Ledger", self.paths.quotesLedgerPath),
            ("Quotes vs. BOM", self.paths.quotesVsBomPath),
            ("Dispatch State", self.paths.stateSavePath),
        ]
        rels: List[str] = []
        for label, path in items:
            rel = fmt(path)
            rels.append(rel)
            self._write(f"  Output: {rel} ({label})")
        return rels

    def _copyClipboard(self, prompt_path: Path) -> bool:
        """Copy prompt text to macOS clipboard via injected or stdlib runner."""
        which = self._which_fn if self._which_fn is not None else shutil.which
        if not which("pbcopy"):
            return False
        runner = (
            self._cmd_runner
            if self._cmd_runner is not None
            else subprocess.run
        )
        runner(
            ["pbcopy"],
            input=prompt_path.read_text("utf-8"),
            text=True,
            check=False,
        )
        self._write("  Copied PENDING_DRAFT_PROMPT.md to macOS clipboard.")
        return True

    def emitReceipts(
        self,
        actionable: Sequence[tuple],
        scanned_alerts: Sequence[str],
        elapsed: float,
        copy_clipboard: bool = False,
    ) -> List[str]:
        """Emit workspace-relative Output receipts, PDF alerts, and CLI hints."""
        fmt = self.paths.formatRel
        manifest_line = self._manifestSummary()
        emitted: List[str] = []
        if not actionable:
            self._write(
                f"\nSync complete in {elapsed:.1f}s. Zero un-drafted threads awaiting reply."
            )
            if manifest_line:
                self._write(manifest_line)
            emitted.extend(self._emitLedgerReceipts())
            return emitted

        prompt_p = self.paths.pendingPromptPath
        arch_dir = self.paths.promptsArchiveDir
        arch_files = (
            sorted(arch_dir.glob("*.md"), key=lambda p: p.stat().st_mtime)
            if arch_dir.is_dir()
            else []
        )
        self._write("\n" + "=" * 80)
        self._write(
            f"CONSOLIDATED PROMPT READY in {elapsed:.1f}s "
            f"({len(actionable)} THREADS BUNDLED):"
        )
        if manifest_line:
            self._write(manifest_line)
        prompt_rel = fmt(prompt_p)
        emitted.append(prompt_rel)
        self._write(f"Output: {prompt_rel}")
        if arch_files:
            arch_rel = fmt(arch_files[-1])
            emitted.append(arch_rel)
            self._write(f"  Output: {arch_rel} (Prompt Archive Copy)")
        emitted.extend(self._emitLedgerReceipts())
        if scanned_alerts:
            self._write(
                f"\n  WARNING -- {len(scanned_alerts)} SCANNED PDF(S) HAD ZERO EXTRACTABLE TEXT:"
            )
            for line in scanned_alerts:
                self._write(f"    - {line}")
        if copy_clipboard:
            self._copyClipboard(prompt_p)
        slug = self.config.project_slug
        if self.config.capture_channel in ("JSON", "RFQ"):
            self._write(
                f"  Next: apply via hodo --project {slug} --draft, or run rfq {slug} draft"
            )
        else:
            self._write(
                f"  Next: apply {fmt(self.paths.draftOutputPath)} via hodo, "
                f"then run rfq {slug} draft"
            )
        self._write("=" * 80 + "\n")
        return emitted
