"""Stateful Sync-to-Gemini-to-Gmail Draft pipeline orchestrator."""

import datetime
import hashlib
import imaplib
import inspect
import json
import os
from pathlib import Path
import ssl
import time
from typing import Any, Callable, ClassVar, Dict, List, Mapping, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request

from mxy.core import mail as common_mail  # AccountConfig
from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import dispatch  # DraftRunner
from mxy.mail import message  # HtmlRenderer, ImapIndexer
from mxy.mail import status  # CockpitExporter, Reporter

from .CyclePackager import CyclePackager

"""Stateful Sync-to-Gemini-to-Gmail Draft pipeline orchestrator."""

"""Stateful Sync-to-Gemini-to-Gmail Draft pipeline orchestrator."""

import datetime
import hashlib
import imaplib
import inspect
import json
import os
from pathlib import Path
import ssl
import time
from typing import Any, Callable, ClassVar, Dict, List, Mapping, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request

from mxy.core import mail as common_mail  # AccountConfig
from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import dispatch  # DraftRunner
from mxy.mail import message  # HtmlRenderer, ImapIndexer
from mxy.mail import status  # CockpitExporter, Reporter

from .CyclePackager import CyclePackager

BridgeCallerFn = Callable[
    [str, Mapping[str, Any], float], Tuple[int, Dict[str, Any]]
]
DraftStagerFn = Callable[[List[dict], dict, dict, Path, bool], None]


class CycleRunner:
    """Orchestrates IMAP sync, loopback enqueue, ingest watch, and drafts."""

    BridgeCallerFn = BridgeCallerFn
    DraftStagerFn = DraftStagerFn
    SCHEMA_VERSION: ClassVar[str] = "1.0"
    AUTO_STATE_FILENAME: ClassVar[str] = "auto_cycle_state.json"
    DEFAULT_BRIDGE_URL: ClassVar[str] = "http://127.0.0.1:8766"
    COMPOSER_QUEUE_PATH: ClassVar[str] = "/composer-queue"
    LOOPBACK_HOSTS: ClassVar[frozenset[str]] = frozenset(
        {"127.0.0.1", "localhost", "::1"}
    )
    DEFAULT_TIMEOUT_SEC: ClassVar[float] = 600.0
    DEFAULT_POLL_SEC: ClassVar[float] = 2.0
    BRIDGE_TIMEOUT_SEC: ClassVar[float] = 15.0
    IMAP_HOST: ClassVar[str] = "imap.gmail.com"
    IMAP_PORT_SSL: ClassVar[int] = 993
    SOCKET_TIMEOUT_SEC: ClassVar[int] = 30

    def __init__(
        self,
        paths: core.Paths,
        store: Optional[core.StateStore] = None,
        config: Optional[core.ProjectConfig] = None,
        packager: Optional[CyclePackager] = None,
        dispatcher: Optional[dispatch.DraftRunner] = None,
        cockpit_exporter: Optional[status.CockpitExporter] = None,
        records_loader: Optional[Callable[[], List[dict]]] = None,
        sync_runner: Optional[Callable[..., None]] = None,
        bridge_caller: Optional[BridgeCallerFn] = None,
        draft_stager: Optional[DraftStagerFn] = None,
        imap_factory: Optional[Callable[[], Any]] = None,
        bridge_url: str = DEFAULT_BRIDGE_URL,
        clock_fn: Callable[[], float] = time.time,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        """Bind RFQ workspace collaborators and injectable IO/clock seams."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self.store = store or core.StateStore(paths, config=self.config)
        renderer = message.HtmlRenderer(
            sender_email=self.config.gmail_user,
            signature_exact_matches=self.config.signature_exact_matches,
            signature_prefix_matches=self.config.signature_prefix_matches,
            ref_labels=(self.config.ref_label, "RFQ Reference", "Reference"),
        )
        self.packager = packager or CyclePackager(
            paths, self.store, config=self.config, sync_runner=sync_runner
        )
        if sync_runner is not None and self.packager.sync_runner is None:
            self.packager.sync_runner = sync_runner
        self.dispatcher = dispatcher or dispatch.DraftRunner(
            paths, self.store, renderer=renderer, config=self.config
        )
        self.cockpit_exporter = cockpit_exporter or status.CockpitExporter(
            paths, self.store, config=self.config
        )
        self.records_loader = records_loader
        self.bridge_url = str(bridge_url or self.DEFAULT_BRIDGE_URL).rstrip("/")
        self._bridge_caller: BridgeCallerFn = (
            bridge_caller or self._defaultBridgeCaller
        )
        self.draft_stager = draft_stager
        self.imap_factory = imap_factory
        self._clock_fn = clock_fn
        self._sleep_fn = sleep_fn

    def statePath(self) -> Path:
        """Return canonical domain path for auto_cycle_state.json."""
        return self.paths.domain_rfq_dir / self.AUTO_STATE_FILENAME

    def loadState(self) -> Dict[str, Any]:
        """Load persisted auto-cycle ledger dictionary or empty baseline."""
        state_p = self.statePath()
        baseline = {
            "schema_version": self.SCHEMA_VERSION,
            "project_slug": self.config.project_slug,
            "last_applied_sha256": "",
        }
        if not state_p.is_file():
            return baseline
        raw = json.loads(state_p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else baseline

    def saveState(self, payload: Mapping[str, Any]) -> Path:
        """Persist auto_cycle_state.json atomically and return its path."""
        target = self.statePath()
        doc = {
            "schema_version": self.SCHEMA_VERSION,
            "project_slug": self.config.project_slug,
            **dict(payload),
        }
        afw_obj = getattr(workspace, "AtomicFileWriter")
        writer = getattr(afw_obj, "AtomicFileWriter", afw_obj)
        writer.write_json_atomic(target, doc)
        return target

    @staticmethod
    def snapshotFile(file_path: Path) -> Dict[str, Any]:
        """Return existence, size, mtime_ns, and SHA-256 digest for file."""
        if not file_path.is_file():
            return {"exists": False, "size": 0, "mtime_ns": 0, "sha256": ""}
        st = file_path.stat()
        digest = hashlib.sha256()
        with file_path.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                digest.update(chunk)
        return {
            "exists": True,
            "size": int(st.st_size),
            "mtime_ns": int(st.st_mtime_ns),
            "sha256": digest.hexdigest(),
        }

    def loadRecords(self) -> List[dict]:
        """Compile campaign vendor and outreach contact records."""
        if self.records_loader is not None:
            return list(self.records_loader())
        pkg_cat = catalog.PackageCatalog(
            renderer=self.dispatcher.renderer, config=self.config
        )
        deadline = (
            self.config.default_deadline
            or catalog.PackageCatalog.defaultDeadline()
        )
        return pkg_cat.buildMessages(
            self.paths.templatePath,
            self.paths.vendorsJsonPath,
            quote_deadline=deadline,
            cc_addr=self.config.gmail_cc,
        )

    @classmethod
    def _assertLoopback(cls, url: str) -> str:
        """Reject non-loopback companion bridge URLs with PermissionError."""
        parsed = urllib.parse.urlsplit(str(url or "").strip())
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme not in ("http", "https")
            or host not in cls.LOOPBACK_HOSTS
        ):
            raise PermissionError(
                "Companion bridge URL must target loopback "
                f"(127.0.0.1 or localhost), got {url!r}."
            )
        return url

    @classmethod
    def _defaultBridgeCaller(
        cls, url: str, payload: Mapping[str, Any], timeout_sec: float
    ) -> Tuple[int, Dict[str, Any]]:
        """POST JSON payload to loopback companion bridge without proxies."""
        cls._assertLoopback(url)
        raw_body = json.dumps(dict(payload)).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=timeout_sec) as resp:
                code = int(getattr(resp, "status", 200) or 200)
                text = resp.read().decode("utf-8", errors="replace")
                return code, json.loads(text) if text.strip() else {}
        except urllib.error.HTTPError as exc:
            err_txt = (
                exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            )
            try:
                err_doc = (
                    json.loads(err_txt)
                    if err_txt.strip()
                    else {"error": err_txt}
                )
            except ValueError:
                err_doc = {"error": err_txt[:240]}
            return int(exc.code), err_doc
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Companion bridge unreachable at {url}: {exc}"
            ) from exc

    def enqueueCycle(
        self,
        attach_spec: Mapping[str, Any],
        timeout_sec: float = BRIDGE_TIMEOUT_SEC,
    ) -> Dict[str, Any]:
        """POST HIGH-gear ATTACH spec to loopback /composer-queue."""
        target_url = f"{self.bridge_url}{self.COMPOSER_QUEUE_PATH}"
        self._assertLoopback(target_url)
        code, resp = self._bridge_caller(
            target_url, dict(attach_spec), float(timeout_sec)
        )
        if code < 200 or code >= 300:
            detail = (resp or {}).get("error") or f"HTTP {code}"
            raise RuntimeError(
                f"Composer queue rejected ATTACH payload at {target_url}: "
                f"{detail}"
            )
        return {
            "url": target_url,
            "status_code": code,
            "response": dict(resp or {}),
        }

    def _probeSettledDraft(
        self, draft_file: Path, baseline: Mapping[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Return file snapshot once draft_file advances and parses as JSON."""
        cur = self.snapshotFile(draft_file)
        if not cur["exists"] or cur["size"] <= 0:
            return None
        changed = (
            not bool(baseline.get("exists"))
            or cur["sha256"] != str(baseline.get("sha256") or "")
            or cur["mtime_ns"] > int(baseline.get("mtime_ns") or 0)
        )
        if not changed:
            return None
        try:
            parsed = self.dispatcher.renderer.parseDraftFile(draft_file)
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        return cur if isinstance(parsed, dict) else None

    def awaitIngest(
        self,
        draft_file: Path,
        baseline: Mapping[str, Any],
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        poll_interval_sec: float = DEFAULT_POLL_SEC,
    ) -> Dict[str, Any]:
        """Poll draft_file until mtime/SHA-256 advances and JSON settles."""
        start_ts = float(self._clock_fn())
        max_wait = max(0.0, float(timeout_sec))
        step = max(0.01, float(poll_interval_sec))
        while True:
            settled = self._probeSettledDraft(draft_file, baseline)
            if settled is not None:
                return settled
            elapsed = float(self._clock_fn()) - start_ts
            if elapsed >= max_wait:
                rel = self.paths.formatRel(draft_file)
                raise TimeoutError(
                    f"Timed out after {elapsed:.1f}s waiting for ingested "
                    f"draft payload at {rel}."
                )
            self._sleep_fn(min(step, max(0.01, max_wait - elapsed)))

    def _runImapDraft(
        self,
        all_records: List[dict],
        state: dict,
        ledger: dict,
        draft_file: Path,
        overwrite: bool,
    ) -> None:
        """Open IMAP connection via mail_credentials.json or env fallback."""
        if self.imap_factory is not None:
            imap = self.imap_factory()
        else:
            acct, app_pw = common_mail.AccountConfig.resolveForEmail(
                self.config.gmail_user
            )
            if not app_pw:
                raise RuntimeError(
                    "IMAP password not found in mail_credentials.json or "
                    "GMAIL_APP_PASSWORD for Gmail Drafts staging."
                )
            host = acct.imap_host if acct is not None else self.IMAP_HOST
            port = acct.imap_port if acct is not None else self.IMAP_PORT_SSL
            imap = imaplib.IMAP4_SSL(
                host,
                port,
                ssl_context=ssl.create_default_context(),
                timeout=self.SOCKET_TIMEOUT_SEC,
            )
            imap.login(self.config.gmail_user, app_pw)
        try:
            message.ImapIndexer.ensureLabel(imap, self.config.gmail_label)
            self.dispatcher.runDraft(
                imap, all_records, state, ledger, draft_file,
                overwrite=overwrite,
            )
        finally:
            message.ImapIndexer.safeLogout(imap)

    @staticmethod
    def _ensureTimestamps(state: dict) -> None:
        """Populate fallback numeric timestamps on legacy message entries."""
        threads_dict = (state or {}).get("threads")
        if not isinstance(threads_dict, dict):
            return
        for t_st in threads_dict.values():
            msgs = t_st.get("messages") if isinstance(t_st, dict) else None
            if not isinstance(msgs, dict):
                continue
            for m_obj in msgs.values():
                if isinstance(m_obj, dict) and "timestamp" not in m_obj:
                    m_obj["timestamp"] = status.Reporter.parseDateTs(
                        str(m_obj.get("date") or "")
                    )

    def refreshCockpit(
        self,
        all_records: List[dict],
        state: dict,
        ledger: dict,
        role: str = "root",
        stalled_days: int = 5,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Write STATUS_DASHBOARD.md and cockpit_summary.json receipts."""
        eff_now = float(now_ts if now_ts is not None else self._clock_fn())
        self._ensureTimestamps(state)
        dash_path = core.PromptRenderer(
            self.paths, store=self.store, config=self.config
        ).writeDashboard(all_records, state)
        cockpit_path, cockpit_doc = self.cockpit_exporter.exportCockpit(
            all_records,
            state,
            ledger,
            role=role,
            stalled_days=max(1, int(stalled_days)),
            now_ts=eff_now,
        )
        return {
            "status_dashboard_path": self.paths.formatRel(dash_path),
            "cockpit_output_path": self.paths.formatRel(cockpit_path),
            "cockpit_role": cockpit_doc["role"],
            "next_actions_count": len(cockpit_doc.get("next_actions") or ()),
        }

    def _stageAndPersist(self, ctx: Dict[str, Any]) -> Dict[str, Any]:
        """Stage non-duplicate Gmail drafts, refresh cockpit, and save state."""
        cur_state, cur_ledger = ctx["state"], ctx["ledger"]
        all_records, sig_sha = ctx["records"], ctx["sig_sha"]
        self._ensureTimestamps(cur_state)
        auto_state = self.loadState()
        skip = (
            not ctx["overwrite"]
            and bool(sig_sha)
            and auto_state.get("last_applied_sha256") == sig_sha
        )
        if not skip:
            stager = self.draft_stager or self._runImapDraft
            stager(
                all_records, cur_state, cur_ledger,
                ctx["target_draft"], ctx["overwrite"],
            )
            if ctx["reload_records"] and ctx["counts"].get(
                "contacts_to_upsert"
            ):
                all_records = self.loadRecords()

        refresh = self.refreshCockpit(
            all_records, cur_state, cur_ledger,
            role=ctx["role"], stalled_days=ctx["stalled_days"],
            now_ts=ctx["eff_now"],
        )
        iso_now = datetime.datetime.fromtimestamp(
            ctx["eff_now"], tz=datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        status_lbl = "idempotent_skip" if skip else "drafts_staged"
        auto_p = self.saveState(
            {
                **auto_state,
                "last_applied_sha256": sig_sha,
                "last_applied_draft_path": ctx["draft_rel"],
                "last_applied_at": iso_now,
                "last_status": status_lbl,
                **refresh,
            }
        )
        return {
            "project_slug": self.config.project_slug,
            "status": status_lbl,
            "dry_run": False,
            "draft_staged": not skip,
            "idempotent_skip": skip,
            "draft_sha256": sig_sha,
            "validated_counts": ctx["counts"],
            "output_paths": {
                "draft_output_path": ctx["draft_rel"],
                "status_dashboard_path": refresh["status_dashboard_path"],
                "cockpit_output_path": refresh["cockpit_output_path"],
                "auto_state_path": self.paths.formatRel(auto_p),
            },
        }

    def applyDraft(
        self,
        draft_file: Optional[Path] = None,
        records: Optional[List[dict]] = None,
        state: Optional[dict] = None,
        ledger: Optional[dict] = None,
        overwrite: bool = False,
        dry_run: bool = False,
        role: str = "root",
        stalled_days: int = 5,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Validate draft_output.json pre-IMAP, stage drafts, and refresh."""
        target = (
            Path(draft_file).expanduser().resolve()
            if draft_file is not None
            else self.paths.resolveDraftFile(None)
        )
        recs = list(records) if records is not None else self.loadRecords()
        validated = self.dispatcher.validateFullDraft(target, recs)
        counts = {k: len(v) for k, v in validated.items()}
        sig = self.snapshotFile(target)
        draft_rel = self.paths.formatRel(target)
        if dry_run:
            return {
                "project_slug": self.config.project_slug,
                "status": "dry_run_validated",
                "dry_run": True,
                "draft_staged": False,
                "idempotent_skip": False,
                "draft_sha256": sig["sha256"],
                "validated_counts": counts,
                "output_paths": {"draft_output_path": draft_rel},
            }

        cur_st = state if state is not None else self.store.loadState()
        cur_led = ledger if ledger is not None else self.store.loadQuotes()
        eff_now = float(now_ts if now_ts is not None else self._clock_fn())
        return self._stageAndPersist(
            {
                "target_draft": target, "draft_rel": draft_rel,
                "sig_sha": sig["sha256"], "counts": counts, "records": recs,
                "reload_records": records is None, "state": cur_st,
                "ledger": cur_led, "overwrite": overwrite, "role": role,
                "stalled_days": stalled_days, "eff_now": eff_now,
            }
        )

    def _finalizePreDraft(
        self,
        cycle_rel: str,
        cycle_payload: Mapping[str, Any],
        ctx: Mapping[str, Any],
    ) -> Tuple[str, bool, Optional[Dict[str, Any]], Dict[str, str]]:
        """Refresh optional cockpit and POST actionable cycle to bridge."""
        out_paths: Dict[str, str] = {"cycle_output_path": cycle_rel}
        ready = bool(cycle_payload.get("ready_to_stage")) and (
            int(cycle_payload.get("actionable_count") or 0) > 0
        )
        if ctx["refresh_cockpit"] and not ctx["dry_run"]:
            ref = self.refreshCockpit(
                ctx["records"], ctx["state"], ctx["ledger"],
                role=ctx["role"], stalled_days=ctx["stalled_days"],
                now_ts=ctx["eff_now"],
            )
            out_paths["status_dashboard_path"] = ref["status_dashboard_path"]
            out_paths["cockpit_output_path"] = ref["cockpit_output_path"]

        if not ctx["enqueue"]:
            st = "cockpit_refreshed" if ctx["refresh_cockpit"] else "cycle_packaged"
            return st, False, None, out_paths
        if not ready:
            return "idle_no_actionable_threads", False, None, out_paths
        if ctx["dry_run"]:
            return "dry_run_ready", False, None, out_paths

        t_spec = ctx["tier_spec"]
        attach_spec = {
            **dict(cycle_payload.get("attach_spec") or {}),
            "gear": t_spec["gear"],
            "tier": t_spec["tier"],
            "model": t_spec["model"],
        }
        bridge_res = self.enqueueCycle(attach_spec)
        return "enqueued_to_composer", True, bridge_res, out_paths

    def _completeCycleTail(
        self,
        pre: Tuple[str, bool, Optional[Dict[str, Any]], Dict[str, str]],
        cycle_payload: Mapping[str, Any],
        ctx: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Optionally await ingest, apply draft output, and return receipt."""
        st_lbl, enqueued, bridge_res, out_paths = pre
        t_spec = ctx["tier_spec"]
        act_cnt = int(cycle_payload["actionable_count"])
        act_keys = list(cycle_payload["actionable_keys"])
        should_apply = (ctx["apply_draft"] or ctx["await_ingest"]) and (
            st_lbl not in ("idle_no_actionable_threads", "dry_run_ready")
        )
        if should_apply:
            if ctx["await_ingest"] and not ctx["dry_run"]:
                self.awaitIngest(
                    ctx["target_draft"], ctx["baseline_sig"],
                    timeout_sec=ctx["timeout_sec"],
                    poll_interval_sec=ctx["poll_interval_sec"],
                )
            applied = self.applyDraft(
                draft_file=ctx["target_draft"], records=ctx["records"],
                state=ctx["state"], ledger=ctx["ledger"],
                overwrite=ctx["overwrite"], dry_run=ctx["dry_run"],
                role=ctx["role"], stalled_days=ctx["stalled_days"],
                now_ts=ctx["eff_now"],
            )
            out_paths.update(applied["output_paths"])
            return {
                **applied, "tier": t_spec["tier"], "model": t_spec["model"],
                "synced": ctx["effective_sync"], "actionable_count": act_cnt,
                "actionable_keys": act_keys, "enqueued": enqueued,
                "bridge_response": bridge_res, "output_paths": out_paths,
            }
        return {
            "project_slug": self.config.project_slug, "status": st_lbl,
            "tier": t_spec["tier"], "model": t_spec["model"],
            "dry_run": bool(ctx["dry_run"]), "synced": ctx["effective_sync"],
            "actionable_count": act_cnt, "actionable_keys": act_keys,
            "enqueued": enqueued, "bridge_response": bridge_res,
            "draft_staged": False, "idempotent_skip": False,
            "output_paths": out_paths,
        }

    def runCycle(
        self,
        records: Optional[List[dict]] = None,
        run_sync: bool = False,
        enqueue: bool = True,
        await_ingest: bool = False,
        apply_draft: bool = False,
        refresh_cockpit: bool = False,
        draft_file: Optional[Path] = None,
        overwrite: bool = False,
        dry_run: bool = False,
        role: str = "root",
        stalled_days: int = 5,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        poll_interval_sec: float = DEFAULT_POLL_SEC,
        sync_opts: Optional[Mapping[str, Any]] = None,
        now_ts: Optional[float] = None,
        tier: str = CyclePackager.DEFAULT_TIER,
    ) -> Dict[str, Any]:
        """Execute end-to-end sync, packaging, enqueue, watch, and staging."""
        t_spec = CyclePackager.resolveTierSpec(tier)
        eff_now = float(now_ts if now_ts is not None else self._clock_fn())
        self.paths.state_in_domain_dir = self.config.state_in_domain_dir
        self.paths.ensureDirs()
        recs = list(records) if records is not None else self.loadRecords()
        state = self.store.loadState()
        uid_cache = self.store.loadUidCache()
        ledger = self.store.loadQuotes()
        target = (
            Path(draft_file).expanduser().resolve()
            if draft_file is not None else self.paths.resolveDraftFile(None)
        )
        if apply_draft and not enqueue and not await_ingest and not run_sync:
            return self.applyDraft(
                draft_file=target, records=recs, state=state, ledger=ledger,
                overwrite=overwrite, dry_run=dry_run, role=role,
                stalled_days=stalled_days, now_ts=eff_now,
            )

        base_sig = self.snapshotFile(target)
        eff_sync = bool(run_sync and not dry_run)
        pkg_fn = self.packager.packageCycle
        pkg_kw: Dict[str, Any] = {
            "run_sync": eff_sync, "sync_opts": sync_opts, "now_ts": eff_now
        }
        params = inspect.signature(pkg_fn).parameters
        has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        if has_var_kw or "tier" in params:
            pkg_kw["tier"] = t_spec["tier"]
        if has_var_kw or "dry_run" in params:
            pkg_kw["dry_run"] = bool(dry_run)
        cycle_path, cycle_payload = pkg_fn(
            recs, recs, state, uid_cache, ledger, **pkg_kw
        )
        ctx: Dict[str, Any] = {
            "records": recs, "state": state, "ledger": ledger,
            "enqueue": enqueue, "await_ingest": await_ingest,
            "apply_draft": apply_draft, "refresh_cockpit": refresh_cockpit,
            "target_draft": target, "baseline_sig": base_sig,
            "effective_sync": eff_sync, "overwrite": overwrite,
            "dry_run": dry_run, "role": role, "stalled_days": stalled_days,
            "timeout_sec": timeout_sec, "poll_interval_sec": poll_interval_sec,
            "eff_now": eff_now, "tier_spec": t_spec,
        }
        pre = self._finalizePreDraft(
            self.paths.formatRel(cycle_path), cycle_payload, ctx
        )
        return self._completeCycleTail(pre, cycle_payload, ctx)
