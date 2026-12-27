"""Prioritized vendor phone call queue, script builder, and interactive stepper."""

import datetime
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import urllib.parse
import webbrowser

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import status  # Reporter, SummaryStore

from .CallMutator import CallMutator


class CallWorkflow:
    """Builds prioritized call queues, OPSEC scripts, and interactive call logs."""

    ALLOWED_AUDIO_EXTENSIONS = CallMutator.ALLOWED_AUDIO_EXTENSIONS

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        reporter: Optional[status.Reporter] = None,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind workspace paths, state store, status reporter, and config."""
        self.paths = paths
        self.store = store
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self.reporter = reporter or status.Reporter(
            paths, store, config=self.config
        )

    @staticmethod
    def _fallbackSearchQuery(record: dict) -> str:
        """Build Gmail web search query when no thread ID or Message-ID exists."""
        is_ext = bool(record.get("external_thread"))
        is_out = core.StateStore.isOutreach(record)
        ref_id = str(record.get("rfq_ref_id") or "").strip()
        if not is_ext and not is_out and ref_id:
            return f'in:anywhere "{ref_id}"'
        t_query = str(record.get("thread_query") or "").strip()
        if t_query:
            return f"in:anywhere {t_query}"
        subj = str(
            record.get("subject") or record.get("category_title") or ""
        ).strip()
        primary_to = str(record.get("primary_to") or "").strip()
        if primary_to and subj:
            return f'in:anywhere to:{primary_to} subject:"{subj}"'
        if subj:
            return f'in:anywhere subject:"{subj}"'
        v_lbl = record.get("vendor_name", record.get("key", ""))
        return f'in:anywhere "{v_lbl}"'

    @classmethod
    def gmailThreadUrl(
        cls,
        record: dict,
        t_st: Optional[dict] = None,
        gmail_user: str = "",
    ) -> str:
        """Build account-scoped Gmail URL for exact thread ID or RFC822 search."""
        user_addr = str(
            gmail_user
            or record.get("sender_email")
            or catalog.PackageCatalog.GMAIL_USER
        ).strip()
        auth_q = (
            f"?authuser={urllib.parse.quote(user_addr, safe='')}"
            if user_addr
            else ""
        )
        base_url = f"https://mail.google.com/mail/{auth_q}"
        st_dict = t_st if isinstance(t_st, dict) else {}
        thrids = [
            str(tid).strip()
            for tid in (st_dict.get("gm_thrids") or [])
            if str(tid).strip()
        ]
        if not thrids and st_dict.get("gm_thrid"):
            thrids = [str(st_dict["gm_thrid"]).strip()]
        for raw_tid in reversed(thrids):
            if raw_tid.isdigit():
                return f"{base_url}#all/{format(int(raw_tid), 'x')}"

        msgs = [
            m
            for m in (st_dict.get("messages") or {}).values()
            if isinstance(m, dict) and str(m.get("message_id") or "").strip()
        ]
        if msgs:
            msgs.sort(key=lambda m: float(m.get("timestamp") or 0.0))
            out_m = [m for m in msgs if m.get("direction") == "WADE_OUTBOUND"]
            chosen = out_m[-1] if out_m else msgs[-1]
            clean_mid = str(chosen["message_id"]).strip().strip("<>")
            if clean_mid:
                q_s = f"in:anywhere rfc822msgid:{clean_mid}"
                return f"{base_url}#search/{urllib.parse.quote(q_s, safe='')}"

        q_str = cls._fallbackSearchQuery(record)
        return f"{base_url}#search/{urllib.parse.quote(q_str, safe='')}"

    def opsecBanner(self, record: dict) -> str:
        """Return concise pre-call OPSEC and entity-isolation reminder."""
        return CallMutator(
            self.paths, config=self.config
        ).opsecBanner(record)

    @staticmethod
    def _conciseScopePhrase(record: dict) -> str:
        """Return short natural-English scope summary suitable for phone calls."""
        bom_items = record.get("bom_items") or []
        scoped = record.get("scoped_item_numbers") or []
        if bom_items and scoped and len(scoped) < len(bom_items):
            picked = [
                str(it.get("short_label") or "")
                for it in bom_items
                if it.get("item_num") in scoped and it.get("short_label")
            ]
            if picked:
                return "; ".join(picked[ : 2])
        cat_title = str(
            record.get("category_title")
            or record.get("rfq_id")
            or "our project scope"
        )
        return re.sub(r"\s*\([^)]{15,}\)", "", cat_title).strip()

    def callScript(
        self,
        record: dict,
        call_tier: str,
        timing: Dict[str, Any],
        bounced_emails: Dict[str, str],
        delivered_emails: Sequence[str],
    ) -> str:
        """Render 30-to-45-second spoken script for P0, P1, or P2 call tiers."""
        sender_co = str(
            record.get("sender_company") or self.config.report_title
        ).strip()
        scope_phrase = self._conciseScopePhrase(record)
        if core.StateStore.isOutreach(record):
            last_d = timing.get("last_touch_date", "recently")
            return (
                f'"Hi, this is Wade Holst calling from {sender_co}. I sent a '
                f"note on {last_d} regarding {scope_phrase} and wanted to "
                "follow up briefly to see if we could find 15 minutes to "
                'connect."'
            )
        if call_tier == "P0_BOUNCED":
            failed_s = ", ".join(bounced_emails.keys()) or (
                record.get("to") or "your sales inbox"
            )
            return (
                f'"Hi, my name is Wade Holst - I am President of {sender_co}. '
                "We are issuing a written Request for Budgetary Quotation for "
                f"{scope_phrase} in Southern Alberta, and our initial email to "
                f"{failed_s} bounced. Could you give me the name and direct "
                "email address of the commercial estimator or account "
                "executive covering Alberta so I can send over our one-page "
                'scope?"'
            )
        if call_tier == "P1_PORTAL_PHONE":
            return (
                f'"Hi, my name is Wade Holst - I am President of {sender_co}. '
                "We are preparing a written Request for Budgetary Quotation "
                f"for {scope_phrase} in Southern Alberta and saw your team "
                "handles initial inquiries by phone. Could you share the name "
                "and direct email address of the commercial estimator covering "
                'Southern Alberta so I can email over our scope sheet?"'
            )
        sent_to = ", ".join(delivered_emails) or (
            record.get("to") or "your commercial inbox"
        )
        touch_lbl = str(timing.get("last_touch_date") or "recently").split(
            " "
        )[0]
        return (
            f'"Hi, my name is Wade Holst - I am President of {sender_co}. I '
            f"emailed a budgetary quotation request on {touch_lbl} to "
            f"{sent_to} covering {scope_phrase} in Southern Alberta. I wanted "
            "to make sure it reached the right estimator rather than sitting "
            "in a general mailbox, and check whether your team is able to put "
            'together a budgetary estimate."'
        )

    def _classifyCallTier(self, rec: dict, eff_st: str) -> Tuple[str, str]:
        """Return (call_tier, log_cmd_hint) for an urgent counterparty."""
        key = rec["key"]
        if eff_st == "BOUNCED_UNREACHED":
            tier = "P0_BOUNCED"
        elif eff_st == "NOT_SENT" and not (rec.get("configured_emails") or []):
            tier = "P1_PORTAL_PHONE"
        else:
            tier = "P2_STALLED"

        slug_tok = str(rec.get("vendor_slug") or rec.get("slug") or key)
        proj = self.config.project_slug
        if tier in ("P0_BOUNCED", "P1_PORTAL_PHONE"):
            hint = (
                f'rfq {proj} log "{slug_tok}" --add-email <rep@company.com> '
                '--notes "Spoke with <Name>; routed RFQ."'
            )
        else:
            hint = (
                f'rfq {proj} log "{slug_tok}" '
                '--notes "Spoke with <Name>; quote expected <Date>." '
                "[--audio <call.m4a>]"
            )
        return tier, hint

    def _buildQueueItem(
        self,
        decl_idx: int,
        rec: dict,
        state: dict,
        quotes_dict: Dict[str, dict],
        summaries_dict: Mapping[str, Any],
        stalled_days: int,
        now_ts: float,
    ) -> Optional[Dict[str, Any]]:
        """Evaluate one counterparty record and return call item if urgent."""
        key = rec["key"]
        sent_dict = state.get("sent") or {}
        t_st = core.StateStore.initThreadState(state, rec)
        eff_st = core.StateStore.offlineStatus(state, key, t_st)
        logs = core.StateStore.loadVendorLogs(self.paths.vendorThreadsDir / key)
        timing = self.reporter.computeTiming(
            t_st,
            logs,
            sent_date_str=str(sent_dict.get(key) or ""),
            now_ts=now_ts,
        )
        q_scope = self.reporter.inferScope(
            rec, quotes_dict.get(key), currency=self.config.currency
        )
        urg = self.reporter.classifyUrgency(
            rec, eff_st, timing, q_scope, stalled_days=stalled_days
        )
        if not urg["needs_call"]:
            return None

        tier, hint = self._classifyCallTier(rec, eff_st)
        bounced = dict(t_st.get("bounced_emails") or {})
        deliv = list(t_st.get("delivered_emails") or [])
        return {
            "decl_idx": decl_idx,
            "priority": urg["priority"],
            "days_since_touch": timing.get("days_since_touch") or 0,
            "call_tier": tier,
            "badge": urg["badge"],
            "record": rec,
            "t_st": t_st,
            "eff_status": eff_st,
            "timing": timing,
            "bounced_emails": bounced,
            "delivered_emails": deliv,
            "phones": str(rec.get("phones") or "—"),
            "gmail_url": self.gmailThreadUrl(
                rec, t_st, gmail_user=self.config.gmail_user
            ),
            "opsec_banner": self.opsecBanner(rec),
            "script": self.callScript(rec, tier, timing, bounced, deliv),
            "log_cmd_hint": hint,
            "thread_summary": summaries_dict.get(key),
        }

    def buildQueue(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS,
        limit: Optional[int] = None,
        now_ts: Optional[float] = None,
        thread_summaries: Optional[dict] = None,
    ) -> List[Dict[str, Any]]:
        """Return prioritized list of counterparties needing a phone call."""
        eff_now = float(now_ts if now_ts is not None else time.time())
        quotes_dict: Dict[str, dict] = (ledger or {}).get("quotes") or {}
        load_sum = getattr(self.store, "loadSummaries", None) or getattr(
            self.store, "load_thread_summaries"
        )
        sum_doc = (
            thread_summaries if thread_summaries is not None else load_sum()
        )
        sum_dict: Mapping[str, Any] = (
            (sum_doc.get("summaries") or {})
            if isinstance(sum_doc, Mapping)
            else {}
        )
        candidates = [
            item
            for idx, rec in enumerate(records)
            for item in (
                self._buildQueueItem(
                    idx,
                    rec,
                    state,
                    quotes_dict,
                    sum_dict,
                    stalled_days,
                    eff_now,
                ),
            )
            if item is not None
        ]
        candidates.sort(
            key=lambda item: (
                int(item["priority"]),
                -int(item["days_since_touch"]),
                int(item["decl_idx"]),
            )
        )
        if limit is not None and limit >= 0:
            return candidates[:limit]
        return candidates

    def formatQueue(
        self,
        queue: Sequence[Dict[str, Any]],
        stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS,
    ) -> str:
        """Render human-scannable call sheet with phones, URLs, and scripts."""
        title = self.config.report_title.upper()
        proj = self.config.project_slug
        tk = "\x60"
        if not queue:
            return (
                f"\n\u2705 {title} CALL QUEUE CLEAR (0 bounced, portal-only, "
                f"or >={stalled_days}d stalled threads needing phone "
                "follow-up)."
            )
        lines: List[str] = [
            "=" * 92,
            f"\U0001f4de {title} PRIORITIZED PHONE CALL QUEUE "
            f"({len(queue)} Call(s) | Stalled Threshold: >={stalled_days}d)",
            "=" * 92,
        ]
        for idx, item in enumerate(queue, 1):
            rec = item["record"]
            sender = rec.get("sender_company", self.config.report_title)
            lines.extend(
                [
                    f"\n[{idx:02d}/{len(queue):02d}] {item['badge']} "
                    f"{rec['vendor_name']} ({rec['key']})",
                    f"  Category & Entity : {rec['rfq_id']} | "
                    f"Call as: {sender}",
                    f"  Phone Number(s)   : {item['phones']}",
                    f"  Gmail Thread URL  : {item['gmail_url']}",
                    f"  OPSEC Guardrail   : {item['opsec_banner']}",
                    *status.SummaryStore.formatBriefLines(
                        item.get("thread_summary"), indent="  "
                    ),
                    f"  30-Sec Script     : {item['script']}",
                    f"  Log Outcome       : {item['log_cmd_hint']}",
                ]
            )
        lines.extend(
            [
                "\n" + "-" * 92,
                f"Tip: Run {tk}rfq {proj} calls --interactive{tk} "
                f"({tk}-i{tk}) to auto-open each Gmail thread in your "
                "browser, step through calls, and log emails/notes/.m4a files.",
                "=" * 92,
            ]
        )
        return "\n".join(lines)

    def printQueue(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS,
        limit: Optional[int] = None,
        now_ts: Optional[float] = None,
        thread_summaries: Optional[dict] = None,
    ) -> List[Dict[str, Any]]:
        """Build and print prioritized phone call queue; return queue items."""
        queue = self.buildQueue(
            records,
            state,
            ledger,
            stalled_days=stalled_days,
            limit=limit,
            now_ts=now_ts,
            thread_summaries=thread_summaries,
        )
        print(self.formatQueue(queue, stalled_days=stalled_days))
        return queue

    def updateEmails(
        self,
        record: dict,
        add_emails: Any = None,
        mark_bad_emails: Any = None,
    ) -> Dict[str, Any]:
        """Atomically add active emails or mark bad emails in vendor/shard."""
        return CallMutator(
            self.paths, config=self.config
        ).updateEmails(
            record, add_emails=add_emails, mark_bad_emails=mark_bad_emails
        )

    def ingestAudio(
        self,
        record: dict,
        audio_file: Path,
        notes: str = "",
        call_date: Optional[datetime.date] = None,
    ) -> Dict[str, Path]:
        """Stage call recording and context.md into data/audiox/meetings/."""
        return CallMutator(
            self.paths, config=self.config
        ).ingestAudio(record, audio_file, notes=notes, call_date=call_date)

    def _presentInteractiveItem(
        self,
        idx: int,
        total: int,
        item: Mapping[str, Any],
        disk_summaries: Mapping[str, Any],
        open_gmail: bool,
        opener: Callable[[str], Any],
    ) -> str:
        """Print interactive call card, optionally open browser, return URL."""
        rec = item["record"]
        gmail_url = str(
            item.get("gmail_url")
            or self.gmailThreadUrl(
                rec, item.get("t_st"), gmail_user=self.config.gmail_user
            )
        )
        sum_obj = item.get("thread_summary") or disk_summaries.get(rec["key"])
        sender = rec.get("sender_company", self.config.report_title)
        print("\n" + "=" * 88)
        print(
            f"\U0001f4de CALL [{idx}/{total}] {item['badge']} "
            f"{rec['vendor_name']} ({rec['key']})"
        )
        print(f"   Call As : {sender}")
        print(f"   Phone   : {item['phones']}")
        print(f"   Gmail   : {gmail_url}")
        print(f"   OPSEC   : {item['opsec_banner']}")
        for s_line in status.SummaryStore.formatBriefLines(
            sum_obj, indent="   "
        ):
            print(s_line)
        print(f"   Script  : {item['script']}")
        print("-" * 88)
        if open_gmail:
            if item.get("call_tier") != "P1_PORTAL_PHONE":
                opener(gmail_url)
                print("   \U0001f310 Opened Gmail thread in browser.")
            else:
                preview_p = self.paths.outRfqsDir / f"{rec['key']}.html"
                if preview_p.is_file():
                    opener(preview_p.resolve().as_uri())
                    print(
                        "   \U0001f310 Opened local RFQ preview in browser "
                        "(phone-only vendor)."
                    )
        return gmail_url

    def _recordCallOutcome(
        self, rec: dict, input_fn: Callable[[str], str]
    ) -> int:
        """Prompt for emails, audio, and notes; return 1 if logged."""
        new_e = input_fn(
            "  New estimator email(s) discovered (comma-sep or Enter): "
        ).strip()
        bad_e = input_fn(
            "  Confirmed dead email(s) to mark bad (comma-sep or Enter): "
        ).strip()
        audio_raw = input_fn(
            "  Path to call audio recording (.m4a/.mp3 or Enter): "
        ).strip()
        notes_raw = input_fn("  Call outcome / quote timeline notes: ").strip()

        parts: List[str] = []
        if new_e or bad_e:
            upd = self.updateEmails(
                rec, add_emails=new_e, mark_bad_emails=bad_e
            )
            if upd["added"]:
                added_s = ", ".join(upd["added"])
                parts.append(f"Added estimator email(s): {added_s}")
                print(f"  \u2705 Added email(s) -> {added_s}")
            if upd["marked_bad"]:
                bad_s = ", ".join(upd["marked_bad"])
                parts.append(f"Marked invalid: {bad_s}")
                print(f"  \U0001f6ab Marked bad     -> {bad_s}")

        combined = " | ".join(p for p in [*parts, notes_raw] if p)
        if audio_raw:
            ing = self.ingestAudio(rec, Path(audio_raw), notes=combined)
            rel_dir = self.paths.formatRel(ing["meeting_dir"])
            print(f"  \U0001f399\ufe0f  Staged audiox recording -> {rel_dir}")
            return 1
        if combined:
            calls_dir = self.paths.vendorThreadsDir / rec["key"] / "calls"
            calls_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            out_p = calls_dir / f"log_{stamp}.md"
            seq = 1
            while out_p.exists():
                seq += 1
                out_p = calls_dir / f"log_{stamp}_{seq}.md"
            out_p.write_text(combined + "\n", encoding="utf-8")
            print(f"  \U0001f4dd Logged call note -> {self.paths.formatRel(out_p)}")
            return 1
        print("  \u23ed\ufe0f  No changes or notes entered; skipping.")
        return 0

    def runInteractive(
        self,
        queue: Sequence[Dict[str, Any]],
        input_fn: Callable[[str], str] = input,
        open_gmail: bool = False,
        browser_open_fn: Optional[Callable[[str], Any]] = None,
    ) -> int:
        """Step through calls interactively, opening threads and logging."""
        if not queue:
            print("\n\u2705 Zero calls in queue.")
            return 0
        load_sum = getattr(self.store, "loadSummaries", None) or getattr(
            self.store, "load_thread_summaries"
        )
        disk_sum = load_sum().get("summaries") or {}
        opener = browser_open_fn or webbrowser.open
        logged = 0
        prompt_s = (
            "Action — [Enter]=log call outcome, [g]=open Gmail, "
            "[s]=skip, [q]=quit: "
        )
        for idx, item in enumerate(queue, 1):
            g_url = self._presentInteractiveItem(
                idx, len(queue), item, disk_sum, open_gmail, opener
            )
            aborted = skipped = False
            while True:
                try:
                    act = input_fn(prompt_s).strip().lower()
                except (EOFError, KeyboardInterrupt):
                    print("\nInteractive call session ended.")
                    aborted = True
                    break
                if act == "g":
                    opener(g_url)
                    print(f"   \U0001f310 Opened Gmail thread -> {g_url}")
                    continue
                aborted = act == "q"
                skipped = act == "s"
                break
            if aborted:
                break
            if not skipped:
                logged += self._recordCallOutcome(item["record"], input_fn)
        print(f"\nInteractive Call Summary: Logged {logged} call outcome(s).")
        return logged

    _save_json_pretty = staticmethod(CallMutator.saveJsonPretty)
    build_gmail_thread_url = gmailThreadUrl
    build_opsec_banner = opsecBanner
    build_call_script = callScript
    build_call_queue = buildQueue
    format_call_queue_report = formatQueue
    print_call_queue = printQueue
    run_interactive_calls = runInteractive
