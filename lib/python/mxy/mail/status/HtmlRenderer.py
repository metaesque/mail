"""Standalone HTML5 dashboard renderer for RFQ category and BOM status."""

import html
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence
import webbrowser

from mxy.mail import core  # Paths, ProjectConfig, StateStore

from .CardRenderer import CardRenderer
from .Reporter import Reporter
from .SummaryStore import SummaryStore


class HtmlRenderer:
    """Renders structured Reporter models into standalone HTML5 files."""

    STYLESHEET = CardRenderer.STYLESHEET
    CLIENT_JS = """
function filterCategories(mode, btn) {
  document.querySelectorAll('.filter-btn[data-filter]').forEach(function(b) {
    b.classList.toggle('active', b === btn);
  });
  document.querySelectorAll('.cat-card').forEach(function(card) {
    if (mode === 'all') { card.style.display = ''; return; }
    card.style.display = card.getAttribute('data-' + mode) === '1' ? '' : 'none';
  });
}
function setAllDetails(openState) {
  document.querySelectorAll('details.cat-card').forEach(function(d) { d.open = openState; });
}
function copyCmd(btn) {
  var cmd = btn.getAttribute('data-cmd') || '';
  if (navigator.clipboard && cmd) {
    navigator.clipboard.writeText(cmd);
    var old = btn.textContent;
    btn.textContent = 'Copied!';
    setTimeout(function() { btn.textContent = old; }, 1200);
  }
}
"""

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        reporter: Optional[Reporter] = None,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind workspace path resolver, state store, reporter, and config."""
        self.paths = paths
        self.store = store
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self.reporter = reporter or Reporter(
            paths, store, config=self.config
        )

    @staticmethod
    def _renderToolbar() -> str:
        """Render interactive category filter and expand/collapse toolbar."""
        el = CardRenderer.el
        filter_defs = (
            ("All Categories", "all", True),
            ("Needs Phone Call", "call", False),
            ("Unread Reply", "action", False),
            ("Blind Spots", "blind", False),
            ("Quoted", "quoted", False),
        )
        btns = [
            el(
                "button",
                title,
                {
                    "type": "button",
                    "class": "filter-btn active" if is_act else "filter-btn",
                    "data-filter": mode,
                    "onclick": f"filterCategories('{mode}', this)",
                },
            )
            for title, mode, is_act in filter_defs
        ]
        btns.append(
            el(
                "button",
                "Expand All",
                {
                    "type": "button",
                    "class": "filter-btn",
                    "onclick": "setAllDetails(true)",
                },
            )
        )
        btns.append(
            el(
                "button",
                "Collapse All",
                {
                    "type": "button",
                    "class": "filter-btn",
                    "onclick": "setAllDetails(false)",
                },
            )
        )
        return el("div", "".join(btns), {"class": "toolbar"})

    @staticmethod
    def _renderTopbar(model: Mapping[str, Any]) -> str:
        """Render dashboard navy topbar with title, sync metadata, and hint."""
        el = CardRenderer.el
        title = html.escape(str(model["report_title"]))
        proj = html.escape(str(model["project_slug"]))
        gen = html.escape(str(model["generated_at"]))
        sync = html.escape(str(model["last_sync"]))
        meta_txt = (
            f"Project: {proj} · Generated: {gen} · "
            f"Last IMAP Sync: {sync} · Run "
        )
        return el(
            "div",
            el("h1", f"{title} — Category, BOM Accuracy & Vendor Status")
            + el("div", meta_txt, {"class": "meta"})
            + el("code", f"rfq {proj} calls -i", {"class": "cmd"}),
            {"class": "topbar"},
        )

    def _loadSummariesMap(
        self, thread_summaries: Optional[dict]
    ) -> Mapping[str, Any]:
        """Resolve thread_summaries dictionary from override or SummaryStore."""
        if thread_summaries is not None:
            doc = thread_summaries
        elif callable(getattr(self.store, "loadSummaries", None)):
            doc = self.store.loadSummaries()
        elif callable(getattr(self.store, "load_thread_summaries", None)):
            doc = self.store.load_thread_summaries()
        else:
            doc = SummaryStore(self.paths, config=self.config).load()
        if isinstance(doc, Mapping):
            return doc.get("summaries") or {}
        return {}

    @classmethod
    def _renderDocument(cls, model: Mapping[str, Any], container: str) -> str:
        """Assemble standalone HTML5 head, body, and script envelope."""
        card = CardRenderer
        title_txt = (
            f"{html.escape(str(model['report_title']))} RFQ Status Dashboard"
        )
        head_el = card.el(
            "head",
            card.openTag("meta", {"charset": "utf-8"})
            + card.openTag(
                "meta",
                {
                    "name": "viewport",
                    "content": "width=device-width, initial-scale=1",
                },
            )
            + card.el("title", title_txt)
            + card.el("style", cls.STYLESHEET),
        )
        body_el = card.el(
            "body",
            cls._renderTopbar(model)
            + container
            + card.el("script", cls.CLIENT_JS),
        )
        doctype = "\x3c!DOCTYPE html\x3e\n"
        return doctype + card.el("html", head_el + body_el, {"lang": "en"}) + "\n"

    def renderHtml(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        contacts_ledger: Optional[dict] = None,
        thread_summaries: Optional[dict] = None,
        stalled_days: int = Reporter.DEFAULT_STALLED_DAYS,
        now_ts: Optional[float] = None,
    ) -> str:
        """Render complete standalone HTML5 status report document."""
        card = CardRenderer
        build_fn = getattr(self.reporter, "buildModel", None) or getattr(
            self.reporter, "build_status_model"
        )
        model = build_fn(
            records,
            state,
            ledger,
            contacts_ledger=contacts_ledger,
            stalled_days=stalled_days,
            now_ts=now_ts,
        )
        summaries = self._loadSummariesMap(thread_summaries)
        cur = str(model["currency"])
        g_user = self.config.gmail_user

        bom_html = "\n".join(
            card.renderCategorySec(
                cat, cur, stalled_days, summaries, gmail_user=g_user
            )
            for cat in model["bom_categories"]
        )
        out_html = "\n".join(
            card.renderOutreachSec(
                ocat, state, stalled_days, summaries, gmail_user=g_user
            )
            for ocat in model["outreach_categories"]
        )
        container = card.el(
            "div",
            card.renderKpiStrip(model, stalled_days)
            + self._renderToolbar()
            + bom_html
            + out_html,
            {"class": "container"},
        )
        return self._renderDocument(model, container)

    def writeReport(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        contacts_ledger: Optional[dict] = None,
        thread_summaries: Optional[dict] = None,
        stalled_days: int = Reporter.DEFAULT_STALLED_DAYS,
        output_path: Optional[Path] = None,
        open_browser: bool = True,
        now_ts: Optional[float] = None,
    ) -> Path:
        """Write standalone HTML status report atomically and optionally open."""
        default_p = getattr(self.paths, "statusHtmlPath", None) or getattr(
            self.paths, "status_html_path"
        )
        target = (
            Path(output_path).expanduser().resolve()
            if output_path is not None
            else default_p
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        html_doc = self.renderHtml(
            records,
            state,
            ledger,
            contacts_ledger=contacts_ledger,
            thread_summaries=thread_summaries,
            stalled_days=stalled_days,
            now_ts=now_ts,
        )
        tmp = target.with_suffix(".html.tmp")
        tmp.write_text(html_doc, encoding="utf-8")
        tmp.replace(target)
        if open_browser:
            webbrowser.open(target.resolve().as_uri())
        return target
