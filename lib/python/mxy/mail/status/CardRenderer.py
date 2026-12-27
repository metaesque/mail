"""HTML5 card, KPI strip, BOM table, and vendor row renderer for RFQ status."""

import html
from pathlib import Path
import re
import urllib.parse
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # StateStore

from .QuoteClassifier import QuoteClassifier
from .SummaryStore import SummaryStore


class CardRenderer:
    """Renders KPI strips, BOM variance tables, and category HTML5 cards."""

    _CSS_PATH: Path = (
        Path(__file__).resolve().parents[5] / "web" / "status_report.css"
    )
    STYLESHEET: str = _CSS_PATH.read_text(encoding="utf-8")

    @staticmethod
    def openTag(
        name: str, attrs: Optional[Dict[str, Optional[str]]] = None
    ) -> str:
        """Build an opening HTML tag via hex escapes safe from stream filters."""
        lt, gt = "\x3c", "\x3e"
        if not attrs:
            return f"{lt}{name}{gt}"
        parts: List[str] = [name]
        for key, val in attrs.items():
            if val is None:
                continue
            if val == "":
                parts.append(key)
            else:
                parts.append(f'{key}="{html.escape(str(val), quote=True)}"')
        return f"{lt}{' '.join(parts)}{gt}"

    @staticmethod
    def _closeTag(name: str) -> str:
        """Build a closing HTML tag via hex escapes."""
        return f"\x3c/{name}\x3e"

    @staticmethod
    def el(
        name: str,
        content: str = "",
        attrs: Optional[Dict[str, Optional[str]]] = None,
    ) -> str:
        """Wrap raw HTML content inside an opening and closing tag."""
        open_s = CardRenderer.openTag(name, attrs)
        return f"{open_s}{content}{CardRenderer._closeTag(name)}"

    @classmethod
    def stylesheet(cls) -> str:
        """Return standalone CSS loaded from tracked mail/web/status_report.css."""
        return cls.STYLESHEET

    @staticmethod
    def gmailThreadUrl(
        record: dict, t_st: Optional[dict] = None, gmail_user: str = ""
    ) -> str:
        """Build account-scoped Gmail URL for thread ID or RFC822 search."""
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
            clean_mid = str(chosen["message_id"]).strip().strip("\x3c\x3e")
            if clean_mid:
                q_s = urllib.parse.quote(
                    f"in:anywhere rfc822msgid:{clean_mid}", safe=""
                )
                return f"{base_url}#search/{q_s}"

        ref_id = str(record.get("rfq_ref_id") or "").strip()
        if (
            not record.get("external_thread")
            and not core.StateStore.isOutreach(record)
            and ref_id
        ):
            q_str = f'in:anywhere "{ref_id}"'
        elif str(record.get("thread_query") or "").strip():
            q_str = f"in:anywhere {str(record['thread_query']).strip()}"
        else:
            subj = str(
                record.get("subject") or record.get("category_title") or ""
            ).strip()
            p_to = str(record.get("primary_to") or "").strip()
            if p_to and subj:
                q_str = f'in:anywhere to:{p_to} subject:"{subj}"'
            elif subj:
                q_str = f'in:anywhere subject:"{subj}"'
            else:
                v_lbl = record.get("vendor_name", record.get("key", ""))
                q_str = f'in:anywhere "{v_lbl}"'
        return f"{base_url}#search/{urllib.parse.quote(q_str, safe='')}"

    @classmethod
    def renderBadge(cls, text: str, tone: str = "neutral") -> str:
        """Render a styled urgency or status pill span."""
        return cls.el(
            "span", html.escape(text), {"class": f"pill pill-{tone}"}
        )

    @staticmethod
    def _cleanLabel(raw: str) -> str:
        """Strip backticks and parentheticals from summary heading labels."""
        no_ticks = str(raw or "").replace("\x60", "")
        no_parens = re.sub(r"\s*\([^)]*\)", "", no_ticks)
        return re.sub(r"\s{2,}", " ", no_parens).strip()

    @classmethod
    def _phoneLinks(cls, raw_phones: str) -> str:
        """Linkify North American phone numbers inside a vendor phone string."""
        escaped = html.escape(str(raw_phones or "—"))

        def _repl(match: re.Match) -> str:
            disp = match.group(0)
            digits = re.sub(r"[^\d+]", "", disp)
            return cls.el("a", disp, {"href": f"tel:{digits}"})

        return re.sub(
            r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}",
            _repl,
            escaped,
        )

    @classmethod
    def _variancePill(cls, var_cell: str, var_diff: Optional[float]) -> str:
        """Render green savings or amber overrun pill for BOM variance cell."""
        if var_diff is None or var_cell == "—":
            return html.escape(var_cell)
        return cls.renderBadge(var_cell, "good" if var_diff <= 0 else "warn")

    @classmethod
    def _renderSummaryLi(cls, entry: Optional[Mapping[str, Any]]) -> str:
        """Render running-summary list item for a thread, or empty string."""
        if not isinstance(entry, Mapping):
            return ""
        headline = str(entry.get("status_headline") or "").strip()
        if not headline:
            return ""
        hops = int(entry.get("incremental_hops") or 0)
        upd = str(entry.get("updated_at") or "").strip()
        bits = [f"Hops {hops}/{SummaryStore.MAX_INCREMENTAL_HOPS}"]
        if upd:
            bits.append(upd)
        meta_el = cls.el(
            "span", html.escape(f"[{' · '.join(bits)}]"), {"class": "ts-meta"}
        )
        hdr = cls.el("b", "Running Summary: ") + html.escape(headline) + meta_el
        parts = [cls.el("div", hdr)]
        sec_defs = (
            ("confirmed_facts", "Confirmed: "),
            ("quoted_options", "Quoted Options: "),
            ("rejected_scope", "Excluded: "),
            ("open_questions", "Open Questions: "),
        )
        lis: List[str] = []
        for f_key, f_lbl in sec_defs:
            items = [
                str(x).strip()
                for x in (entry.get(f_key) or [])
                if str(x).strip()
            ]
            if items:
                joined = html.escape(" · ".join(items))
                lis.append(cls.el("li", cls.el("b", f_lbl) + joined))
        if lis:
            parts.append(cls.el("ul", "".join(lis), {"class": "sub-list"}))
        box = cls.el("div", "".join(parts), {"class": "thread-summary-box"})
        return cls.el("li", box)

    @classmethod
    def renderKpiStrip(cls, model: Mapping[str, Any], stalled_days: int) -> str:
        """Render top four-card KPI summary grid for the HTML5 dashboard."""
        cur = str(model["currency"])
        rup = model["rollup"]
        fmt = QuoteClassifier.formatMoney
        bom_cats = model["bom_categories"]
        calls = sum(1 for c in bom_cats if c["needs_call"])
        acts = sum(1 for c in bom_cats if c["needs_action"])
        blinds = sum(1 for c in bom_cats if c["has_blind_spot"])
        mid_var = (
            rup["quoted_pkg_variance"]
            if rup["quoted_pkg_cnt"] > 0
            else rup["partial_item_variance"]
        )
        cov_str = html.escape(fmt(rup["covered_pred"], cur))
        sync_str = html.escape(str(model["last_sync"]))
        cards = [
            (
                "Predicted BOM Total",
                html.escape(fmt(rup["total_bom_pred"], cur)),
                f"{len(bom_cats)} BOM categories · "
                f"{model['bom_vendor_count']} vendors",
            ),
            (
                "Quoted BOM Coverage",
                f"{rup['coverage_pct']:.1f}% ({cov_str})",
                f"Full Pkg: {rup['quoted_pkg_cnt']} · "
                f"Sub-Items: {rup['partial_item_cnt']}",
            ),
            (
                "Quoted Mid vs. Predicted",
                html.escape(mid_var),
                f"Sub-Item Mid Var: "
                f"{html.escape(rup['partial_item_variance'])}",
            ),
            (
                "Immediate Triage Queue",
                f"{calls} Call · {acts} Reply · {blinds} Blind",
                f"Stalled threshold: >={stalled_days}d · "
                f"Last sync: {sync_str}",
            ),
        ]
        inner = "".join(
            cls.el(
                "div",
                cls.el("div", lbl, {"class": "lbl"})
                + cls.el("div", val, {"class": "val"})
                + cls.el("div", sub, {"class": "sub"}),
                {"class": "kpi-card"},
            )
            for lbl, val, sub in cards
        )
        return cls.el("div", inner, {"class": "kpi-grid"})

    @classmethod
    def renderBomTable(
        cls, bom_rows: Sequence[Mapping[str, Any]], cur_code: str
    ) -> str:
        """Render Predicted-vs-Quoted BOM HTML table for a package card."""
        if not bom_rows:
            return ""
        num_attr = {"class": "num"}
        hdr_cells = (
            cls.el("th", "Item")
            + cls.el("th", "BOM Scope Item")
            + cls.el("th", f"Predicted ({html.escape(cur_code)})", num_attr)
            + cls.el("th", "Quote Min", num_attr)
            + cls.el("th", "Quote Max", num_attr)
            + cls.el("th", "Mid vs. Predicted", num_attr)
            + cls.el("th", "Quoted By")
        )
        thead = cls.el("thead", cls.el("tr", hdr_cells))
        trs = [
            cls.el(
                "tr",
                cls.el("td", cls.el("b", f"#{br['item_num']}"))
                + cls.el("td", html.escape(str(br["full_label"])))
                + cls.el("td", html.escape(str(br["pred_cell"])), num_attr)
                + cls.el("td", html.escape(str(br["min_cell"])), num_attr)
                + cls.el("td", html.escape(str(br["max_cell"])), num_attr)
                + cls.el(
                    "td",
                    cls._variancePill(str(br["var_cell"]), br.get("var_diff")),
                    num_attr,
                )
                + cls.el("td", html.escape(str(br["by_cell"]))),
                None if br["is_capex"] else {"class": "spec-row"},
            )
            for br in bom_rows
        ]
        return cls.el("table", thead + cls.el("tbody", "".join(trs)), {"class": "bom-table"})

    @classmethod
    def _vendorHead(cls, vi: Mapping[str, Any], gmail_user: str) -> str:
        """Render vendor urgency badge, name, Gmail link, and log button."""
        rec, urg = vi["record"], vi["urgency"]
        g_url = cls.gmailThreadUrl(rec, vi["t_st"], gmail_user=gmail_user)
        g_btn = cls.el(
            "a",
            "Open Gmail",
            {
                "href": g_url,
                "target": "_blank",
                "rel": "noopener",
                "class": "gmail-link",
                "title": "Open matching thread in Gmail",
            },
        )
        c_btn = cls.el(
            "button",
            "Copy Log Cmd",
            {
                "type": "button",
                "class": "copy-btn",
                "data-cmd": str(vi["log_cmd"]),
                "onclick": "copyCmd(this)",
                "title": str(vi["log_cmd"]),
            },
        )
        return (
            f"{cls.renderBadge(urg['badge'], urg['tone'])} "
            + cls.el("b", html.escape(str(vi["vendor_slug"])))
            + f" — {html.escape(str(vi['vendor_name']))}"
            + g_btn
            + c_btn
        )

    @classmethod
    def _renderVendorItem(
        cls,
        vi: Mapping[str, Any],
        summaries: Mapping[str, Any],
        gmail_user: str,
    ) -> str:
        """Render one vendor status list item with links and running summary."""
        rec = vi["record"]
        deliv, att = vi["delivered_emails"], vi["attempted_emails"]
        sub: List[str] = [
            cls.el(
                "li",
                cls.el("b", "Status: ")
                + f"{html.escape(str(vi['eff_status']))} · Active/Attempted: "
                + f"{len(deliv)}/{len(att)} · "
                + cls.el("b", "Last Touch: ")
                + html.escape(str(vi["timing"]["last_touch_date"])),
            )
        ]
        if deliv:
            links = ", ".join(
                cls.el("a", html.escape(a), {"href": f"mailto:{a}"})
                for a in deliv
            )
            sub.append(cls.el("li", cls.el("b", "Reached: ") + links))
        elif rec.get("configured_emails"):
            t_addrs = ", ".join(html.escape(a) for a in rec["configured_emails"])
            sub.append(cls.el("li", cls.el("b", "Target: ") + t_addrs))
        if vi["invalid_parts"]:
            inv_txt = html.escape("; ".join(vi["invalid_parts"]))
            sub.append(cls.el("li", cls.el("b", "Invalid/Bounced: ") + inv_txt))
        if vi["phones"] and vi["phones"] != "—":
            sub.append(
                cls.el("li", cls.el("b", "Phone: ") + cls._phoneLinks(str(vi["phones"])))
            )
        q_entry = vi["quote_entry"]
        if isinstance(q_entry, dict) and q_entry:
            lt_s = html.escape(str(q_entry.get("lead_time_weeks") or "—").strip())
            raw_q = html.escape(str(q_entry.get("quoted_price_raw") or "—"))
            sub.append(
                cls.el("li", cls.el("b", "Quote: ") + raw_q + " · " + cls.el("b", "Lead Time: ") + lt_s)
            )
        ts_li = cls._renderSummaryLi(summaries.get(str(rec["key"])))
        if ts_li:
            sub.append(ts_li)
        head = cls._vendorHead(vi, gmail_user)
        return cls.el("li", head + cls.el("ul", "".join(sub), {"class": "sub-list"}))

    @classmethod
    def renderVendorRows(
        cls,
        vendors: Sequence[Mapping[str, Any]],
        summaries: Mapping[str, Any],
        gmail_user: str = "",
    ) -> str:
        """Render per-vendor status, mailto/tel links, quotes, and summaries."""
        items = "".join(
            cls._renderVendorItem(vi, summaries, gmail_user) for vi in vendors
        )
        return cls.el("ul", items, {"class": "clean-list"})

    @classmethod
    def _categoryPill(cls, cat: Mapping[str, Any]) -> str:
        """Choose summary urgency pill for a BOM category details header."""
        if cat["needs_action"]:
            return cls.renderBadge("ACTION NEEDED", "danger")
        if cat["has_blind_spot"]:
            return cls.renderBadge("BLIND SPOT", "danger")
        if cat["needs_call"]:
            cnt = len(cat["call_now_names"])
            return cls.renderBadge(f"CALL QUEUE · {cnt}", "warn")
        if cat["has_quote"]:
            return cls.renderBadge(
                f"QUOTED · {cat['quoted_total_cnt']}", "good"
            )
        return cls.renderBadge("ACTIVE", "info")

    @classmethod
    def _renderCatOverview(
        cls, cat: Mapping[str, Any], stalled_days: int
    ) -> str:
        """Render Overview bullet list for a collapsible BOM category card."""
        q_summary = (
            f"{cat['quoted_total_cnt']} quoted "
            f"({cat['quoted_full_cnt']} full, "
            f"{cat['quoted_part_cnt']} partial)"
        )
        funnel = (
            cls.el("b", "Funnel: ")
            + f"{cat['configured_cnt']} configured · "
            + cls.el("b", f"{cat['reached_cnt']} reached")
            + f" · {cat['replied_cnt']} replied · "
            + cls.el("b", q_summary)
            + f" · {cat['stalled_cnt']} stalled (>={stalled_days}d) · "
            + f"{cat['unreached_cnt']} bounced · "
            + f"{cat['unsent_cnt']} unsent/staged"
        )
        health = html.escape(" | ".join(cat["health_parts"]))
        return cls.el(
            "ul",
            cls.el(
                "li",
                cls.el("b", "Scope Title: ") + html.escape(str(cat["title"])),
            )
            + cls.el("li", funnel)
            + cls.el("li", cls.el("b", "Health: ") + health),
            {"class": "clean-list"},
        )

    @classmethod
    def renderCategorySec(
        cls,
        cat: Mapping[str, Any],
        cur_code: str,
        stalled_days: int,
        summaries: Mapping[str, Any],
        gmail_user: str = "",
    ) -> str:
        """Render collapsible BOM category card with Overview, BOM, Vendors."""
        left = cls.el(
            "span",
            f"{html.escape(cls._cleanLabel(cat['rfq_id']))} · "
            f"{html.escape(cls._cleanLabel(cat['sender_company']))}",
        )
        sum_el = cls.el(
            "summary",
            left + cls._categoryPill(cat),
            {"title": f"{cat['title']} — {cat['bom_ids']}"},
        )
        base_li = cls.el(
            "li",
            cls.el("b", f"Package Baseline ({html.escape(str(cat['bom_ids']))}): ")
            + "Predicted "
            + cls.el("b", html.escape(str(cat["pred_pkg_str"])))
            + " · Full-Package Quotes: "
            + html.escape(str(cat["pkg_q_summary"])),
        )
        cov_lis = "".join(
            cls.el(
                "li",
                cls.el("b", html.escape(str(vi["vendor_slug"])))
                + f": {html.escape(str(vi['scope_label']))} &rarr; "
                + html.escape(str(vi["coverage_summary"])),
            )
            for vi in cat["vendors"]
        )
        cov_ul = cls.el(
            "ul",
            cls.el("li", cls.el("b", "Per-Vendor BOM Coverage:") + cls.el("ul", cov_lis, {"class": "sub-list"})),
            {"class": "clean-list"},
        )
        body = cls.el(
            "div",
            cls.el("div", "Overview", {"class": "sec-title"})
            + cls._renderCatOverview(cat, stalled_days)
            + cls.el("div", "BOM", {"class": "sec-title"})
            + cls.el("ul", base_li, {"class": "clean-list"})
            + cls.renderBomTable(cat["bom_rows"], cur_code)
            + cov_ul
            + cls.el("div", "Vendors", {"class": "sec-title"})
            + cls.renderVendorRows(cat["vendors"], summaries, gmail_user=gmail_user),
            {"class": "cat-body"},
        )
        attrs = {
            "class": "cat-card",
            "open": "",
            "data-call": "1" if cat["needs_call"] else "0",
            "data-action": "1" if cat["needs_action"] else "0",
            "data-blind": "1" if cat["has_blind_spot"] else "0",
            "data-quoted": "1" if cat["has_quote"] else "0",
        }
        return cls.el("details", sum_el + body, attrs)

    @classmethod
    def _renderContactItem(
        cls,
        ci: Mapping[str, Any],
        threads: Mapping[str, Any],
        summaries: Mapping[str, Any],
        gmail_user: str,
    ) -> str:
        """Render one stakeholder outreach contact item and dossier summary."""
        urg = ci["urgency"]
        g_url = cls.gmailThreadUrl(
            ci["record"], threads.get(ci["key"]), gmail_user=gmail_user
        )
        g_btn = cls.el(
            "a",
            "Open Gmail",
            {
                "href": g_url,
                "target": "_blank",
                "rel": "noopener",
                "class": "gmail-link",
            },
        )
        pid = (
            f"{html.escape(str(ci['person_id']))} — "
            if ci["person_id"]
            else ""
        )
        head = (
            f"{cls.renderBadge(urg['badge'], urg['tone'])} {pid}"
            + cls.el("b", html.escape(str(ci["display_name"])))
            + f" ({html.escape(str(ci['key']))}) · T{ci['opsec_tier']} "
            + html.escape(str(ci["nda_label"]))
            + g_btn
        )
        sub = [
            cls.el(
                "li",
                cls.el("b", "Status: ")
                + f"{html.escape(str(ci['eff_status']))} · "
                + cls.el("b", "Emails: ")
                + f"{html.escape(str(ci['emails']))} · "
                + cls.el("b", "Phone: ")
                + f"{cls._phoneLinks(str(ci['phones']))} · "
                + cls.el("b", "Last Touch: ")
                + html.escape(str(ci["last_touch_date"])),
            ),
            cls.el(
                "li",
                cls.el("b", "Dossier: ")
                + f"{ci['facts_cnt']} fact(s) · "
                + cls.el("b", "Next Steps: ")
                + html.escape(str(ci["next_steps"])),
            ),
        ]
        ts_li = cls._renderSummaryLi(summaries.get(str(ci["key"])))
        if ts_li:
            sub.append(ts_li)
        return cls.el(
            "li", head + cls.el("ul", "".join(sub), {"class": "sub-list"})
        )

    @classmethod
    def renderOutreachSec(
        cls,
        ocat: Mapping[str, Any],
        state: Mapping[str, Any],
        stalled_days: int,
        summaries: Mapping[str, Any],
        gmail_user: str = "",
    ) -> str:
        """Render collapsible stakeholder outreach shard card."""
        clean_t = cls._cleanLabel(f"{ocat['rfq_id']} · {ocat['title']}")
        sum_el = cls.el(
            "summary",
            cls.el("span", html.escape(clean_t))
            + cls.renderBadge(f"OUTREACH · {ocat['tracked_cnt']}", "neutral"),
            {"title": str(ocat["title"])},
        )
        ov_ul = cls.el(
            "ul",
            cls.el(
                "li",
                cls.el("b", "Contacts: ")
                + f"{ocat['tracked_cnt']} tracked · "
                + f"{ocat['reached_cnt']} active/reached · "
                + f"{ocat['action_cnt']} awaiting reply · "
                + f"{ocat['stalled_cnt']} stalled (>={stalled_days}d)",
            ),
            {"class": "clean-list"},
        )
        threads = state.get("threads") or {}
        c_items = "".join(
            cls._renderContactItem(ci, threads, summaries, gmail_user)
            for ci in ocat["contacts"]
        )
        body = cls.el(
            "div",
            cls.el("div", "Overview", {"class": "sec-title"})
            + ov_ul
            + cls.el("div", "Contacts", {"class": "sec-title"})
            + cls.el("ul", c_items, {"class": "clean-list"}),
            {"class": "cat-body"},
        )
        return cls.el(
            "details",
            sum_el + body,
            {
                "class": "cat-card",
                "open": "",
                "data-call": "1" if ocat["stalled_cnt"] > 0 else "0",
                "data-action": "1" if ocat["action_cnt"] > 0 else "0",
                "data-blind": "0",
                "data-quoted": "0",
            },
        )
