"""RFQ currency formatter, thread timing calculator, and quote classifier."""

import datetime
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.mail import core  # StateStore


class QuoteClassifier:
    """Formats quote variances, computes thread timing, and classifies urgency."""

    CUR = "\x24"
    DEFAULT_STALLED_DAYS = 5
    DECLINED_TOKENS = (
        "declined",
        "closed -",
        "closed (",
        "rejected",
        "withdrawn",
    )
    _NON_CAPEX_TYPES = (
        "opex",
        "operat",
        "recurr",
        "lease",
        "retainer",
        "annual",
        "monthly",
        "pass_through",
        "passthrough",
        "tariff",
        "service_fee",
    )
    _NON_CAPEX_UNITS = (
        "/yr",
        "/year",
        "/mo",
        "/month",
        "per year",
        "per month",
        "/mwh",
        "/kwh",
        "/gj",
        "opex",
    )
    _FIXED_STATUS_URGENCY: Dict[str, Tuple[str, str, bool, bool, bool, int]] = {
        "VENDOR_REPLIED_ACTION_NEEDED": (
            "[ACTION NEEDED - REPLY]",
            "danger",
            False,
            False,
            False,
            10,
        ),
        "REPLY_DRAFT_STAGED": (
            "[REPLY DRAFT STAGED]",
            "info",
            False,
            False,
            False,
            40,
        ),
        "BOUNCED_UNREACHED": (
            "[UNREACHED - CALL]",
            "danger",
            True,
            False,
            True,
            15,
        ),
        "BOUNCED_REPLACEMENT_QUEUED": (
            "[REPLACEMENT QUEUED]",
            "warn",
            False,
            False,
            True,
            25,
        ),
        "DRAFT_STAGED": (
            "[INITIAL DRAFT STAGED]",
            "info",
            False,
            False,
            False,
            45,
        ),
        "EXTERNAL_NO_MATCH": (
            "[NO GMAIL MATCH]",
            "muted",
            False,
            False,
            True,
            50,
        ),
    }

    @classmethod
    def formatMoney(
        cls, amount: Optional[float], currency: str = "USD"
    ) -> str:
        """Format numeric currency value cleanly or return em-dash."""
        if amount is None:
            return "—"
        return f"{cls.CUR}{amount:,.0f} {currency}"

    @classmethod
    def formatVariance(
        cls, mid_val: Optional[float], pred_val: Optional[float]
    ) -> str:
        """Format midpoint-minus-predicted delta and percentage variance."""
        if mid_val is None or pred_val is None or pred_val <= 0:
            return "—"
        diff = mid_val - pred_val
        pct = (diff / pred_val) * 100.0
        sign = "+" if diff >= 0 else "-"
        return f"{sign}{cls.CUR}{abs(diff):,.0f} ({pct:+.1f}%)"

    @classmethod
    def isCapexItem(
        cls, item: Any, pkg: Optional[Mapping[str, Any]] = None
    ) -> bool:
        """Return True when a BOM item represents one-time capital spend."""
        if isinstance(item, Mapping):
            if isinstance(item.get("is_capex"), bool):
                return bool(item["is_capex"])
            if item.get("is_opex") is True or item.get("exclude_from_capex"):
                return False
            if isinstance(pkg, Mapping) and isinstance(
                pkg.get("is_capex"), bool
            ):
                if not pkg["is_capex"]:
                    return False
            ctype = str(
                item.get("cost_type")
                or item.get("spend_type")
                or item.get("budget_type")
                or item.get("billing_type")
                or ""
            ).strip().lower()
            if ctype:
                if any(tok in ctype for tok in cls._NON_CAPEX_TYPES):
                    return False
                if "capex" in ctype or "capital" in ctype:
                    return True
            probe = " ".join(
                str(item.get(k) or "")
                for k in (
                    "unit",
                    "predicted_raw",
                    "predicted_cost_raw",
                    "price_basis",
                    "name",
                    "item",
                    "label",
                )
            ).lower()
            return not any(tok in probe for tok in cls._NON_CAPEX_UNITS)
        if isinstance(item, str):
            low = item.strip().lower()
            return not any(tok in low for tok in cls._NON_CAPEX_UNITS)
        return True

    @staticmethod
    def parseDateTs(date_str: str) -> float:
        """Parse YYYY-MM-DD or ISO timestamp into epoch seconds, or 0.0."""
        raw = str(date_str or "").strip()
        if not raw:
            return 0.0
        head = raw[ : 19]
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d",
        ):
            try:
                return datetime.datetime.strptime(head, fmt).timestamp()
            except ValueError:
                continue
        try:
            return datetime.datetime.fromisoformat(raw).timestamp()
        except ValueError:
            return 0.0

    @classmethod
    def _scanMessageTimestamps(
        cls, t_st: dict, sent_date_str: str
    ) -> Tuple[float, str, float, str]:
        """Extract latest outbound and inbound timestamps from thread state."""
        real_msgs = [
            m
            for m in (t_st.get("messages") or {}).values()
            if isinstance(m, dict)
            and m.get("direction") not in ("BOUNCE_DSN", "VENDOR_OOO")
        ]
        real_msgs.sort(key=lambda m: float(m.get("timestamp") or 0.0))

        last_out_ts, last_out_date = 0.0, ""
        last_in_ts, last_in_date = 0.0, ""
        for msg in real_msgs:
            ts = float(msg.get("timestamp") or 0.0) or cls.parseDateTs(
                str(msg.get("date") or "")
            )
            d_str = str(msg.get("date") or "")
            if msg.get("direction") == "WADE_OUTBOUND" and ts >= last_out_ts:
                last_out_ts, last_out_date = ts, d_str
            elif msg.get("direction") == "VENDOR_INBOUND" and ts >= last_in_ts:
                last_in_ts, last_in_date = ts, d_str

        if last_out_ts <= 0.0 and sent_date_str:
            fb_sent = cls.parseDateTs(sent_date_str)
            if fb_sent > 0.0:
                last_out_ts, last_out_date = fb_sent, str(sent_date_str)
        return last_out_ts, last_out_date, last_in_ts, last_in_date

    @classmethod
    def computeTiming(
        cls,
        t_st: dict,
        call_logs: Sequence[dict],
        sent_date_str: str = "",
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Compute latest outbound, inbound, call, and stalled-day metrics."""
        eff_now = float(now_ts if now_ts is not None else time.time())
        out_ts, out_d, in_ts, in_d = cls._scanMessageTimestamps(
            t_st, sent_date_str
        )
        call_ts, call_d = 0.0, ""
        for entry in call_logs or ():
            c_ts = float(entry.get("timestamp") or 0.0)
            if c_ts >= call_ts:
                call_ts, call_d = c_ts, str(entry.get("date") or "")

        candidates: List[Tuple[float, str]] = [
            (out_ts, out_d),
            (in_ts, in_d),
            (call_ts, call_d),
        ]
        touch_ts, touch_date = max(candidates, key=lambda pair: pair[0])
        if touch_ts > 0.0 and not touch_date:
            touch_date = datetime.datetime.fromtimestamp(touch_ts).strftime(
                "%Y-%m-%d %H:%M"
            )

        our_latest = max(out_ts, call_ts)
        ref_wait = our_latest if our_latest > 0.0 else touch_ts
        days_since: Optional[int] = None
        if ref_wait > 0.0 and eff_now >= ref_wait:
            days_since = int((eff_now - ref_wait) // 86400)

        return {
            "last_outbound_ts": out_ts,
            "last_inbound_ts": in_ts,
            "last_call_ts": call_ts,
            "last_touch_ts": touch_ts,
            "last_touch_date": touch_date or "—",
            "days_since_touch": days_since,
            "has_inbound_reply": in_ts > 0.0,
            "awaiting_counterparty": our_latest > in_ts,
        }

    @classmethod
    def numericQuote(
        cls, quote_entry: Optional[dict], currency: str = "USD"
    ) -> Optional[float]:
        """Extract positive numeric quote amount in campaign currency."""
        if not isinstance(quote_entry, dict):
            return None
        is_cad = str(currency or "USD").strip().upper() == "CAD"
        if is_cad:
            val = quote_entry.get("quoted_price_cad")
            if val is None:
                val = quote_entry.get("quoted_price_usd")
        else:
            val = quote_entry.get("quoted_price_usd")
        if (
            isinstance(val, (int, float))
            and not isinstance(val, bool)
            and float(val) > 0.0
        ):
            return float(val)
        return None

    @classmethod
    def _isDeclinedEntry(cls, quote_entry: Optional[dict]) -> bool:
        """Return True when quote_entry marks the thread declined or closed."""
        if not isinstance(quote_entry, dict):
            return False
        explicit = str(quote_entry.get("quote_scope") or "").strip().lower()
        if explicit == "declined":
            return True
        lt_low = str(quote_entry.get("lead_time_weeks") or "").strip().lower()
        raw_low = (
            str(quote_entry.get("quoted_price_raw") or "").strip().lower()
        )
        if any(
            lt_low.startswith(tok) or tok in lt_low
            for tok in cls.DECLINED_TOKENS
        ):
            return True
        return any(
            tok in raw_low for tok in ("declined", "file #80405 closed")
        )

    @staticmethod
    def allPackageItems(record: dict) -> List[str]:
        """Resolve full package item list with vendor_items fallback."""
        all_items = record.get("all_package_items")
        if isinstance(all_items, list) and all_items:
            return [str(x) for x in all_items]
        v_items = record.get("vendor_items")
        if isinstance(v_items, list) and v_items:
            return [str(x) for x in v_items]
        return []

    @classmethod
    def scopedItemNums(cls, record: dict) -> List[int]:
        """Resolve 1-based scoped item numbers requested from record."""
        scoped = record.get("scoped_item_numbers")
        if isinstance(scoped, list) and scoped:
            return [int(i) for i in scoped]
        all_items = cls.allPackageItems(record)
        return list(range(1, len(all_items) + 1))

    @classmethod
    def itemQuotesMap(
        cls,
        record: dict,
        quote_entry: Optional[dict],
        currency: str = "USD",
    ) -> Dict[int, float]:
        """Return 1-based item_num to numeric quote dict for a vendor entry."""
        if not isinstance(quote_entry, dict) or cls._isDeclinedEntry(
            quote_entry
        ):
            return {}
        out: Dict[int, float] = {}
        raw_dict = quote_entry.get("item_quotes")
        if isinstance(raw_dict, dict):
            for k, v in raw_dict.items():
                try:
                    inum = int(str(k).strip())
                except ValueError:
                    continue
                if (
                    isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    and float(v) > 0.0
                ):
                    out[inum] = float(v)
        if out:
            return out

        scoped = cls.scopedItemNums(record)
        num_q = cls.numericQuote(quote_entry, currency=currency)
        if num_q is not None and len(scoped) == 1:
            out[scoped[0]] = num_q
        return out

    @classmethod
    def inferScope(
        cls,
        record: dict,
        quote_entry: Optional[dict],
        currency: str = "USD",
    ) -> str:
        """Classify quote coverage as none, declined, pending_rom, or scope."""
        if not isinstance(quote_entry, dict) or not quote_entry:
            return "none"
        if cls._isDeclinedEntry(quote_entry):
            return "declined"

        explicit = str(quote_entry.get("quote_scope") or "").strip().lower()
        if explicit in ("full", "partial", "pending_rom", "declined"):
            return explicit

        all_items = cls.allPackageItems(record)
        scoped = cls.scopedItemNums(record)
        num_q = cls.numericQuote(quote_entry, currency=currency)
        item_dict = cls.itemQuotesMap(record, quote_entry, currency=currency)
        if num_q is None and not item_dict:
            return "pending_rom"

        total_cnt = len(all_items)
        if total_cnt > 1:
            if item_dict and len(item_dict) < total_cnt and num_q is None:
                return "partial"
            if 0 < len(scoped) < total_cnt:
                return "partial"
        return "full"

    @staticmethod
    def _makeUrgency(
        badge: str,
        tone: str,
        needs_call: bool,
        is_stalled: bool,
        is_unreached: bool,
        priority: int,
    ) -> Dict[str, Any]:
        """Build a standardized vendor urgency classification dictionary."""
        return {
            "badge": badge,
            "tone": tone,
            "needs_call": needs_call,
            "is_stalled": is_stalled,
            "is_unreached": is_unreached,
            "priority": priority,
        }

    @classmethod
    def classifyUrgency(
        cls,
        record: dict,
        eff_status: str,
        timing: Dict[str, Any],
        quote_scope: str,
        stalled_days: int = DEFAULT_STALLED_DAYS,
    ) -> Dict[str, Any]:
        """Return urgency badge, tone, call-needed flag, and priority rank."""
        if quote_scope == "declined":
            return cls._makeUrgency(
                "[DECLINED/CLOSED]", "muted", False, False, False, 90
            )
        fixed = cls._FIXED_STATUS_URGENCY.get(eff_status)
        if fixed is not None:
            return cls._makeUrgency(*fixed)

        if eff_status == "NOT_SENT":
            is_ext = bool(record.get("external_thread"))
            is_out = core.StateStore.isOutreach(record)
            cfg_emails = record.get("configured_emails") or []
            if not cfg_emails and not is_ext and not is_out:
                return cls._makeUrgency(
                    "[PORTAL/PHONE - CALL]", "danger", True, False, True, 20
                )
            return cls._makeUrgency(
                "[NOT SENT]", "warn", False, False, True, 35
            )

        if quote_scope == "full":
            return cls._makeUrgency(
                "[QUOTED - FULL]", "good", False, False, False, 80
            )
        if quote_scope == "partial":
            return cls._makeUrgency(
                "[QUOTED - PARTIAL]", "good", False, False, False, 75
            )

        days = timing.get("days_since_touch")
        threshold = max(int(stalled_days), 1)
        if (
            days is not None
            and days >= threshold
            and timing.get("awaiting_counterparty", True)
        ):
            return cls._makeUrgency(
                f"[STALLED {days}d - CALL]", "warn", True, True, False, 30
            )

        age_tag = f"{days}d" if days is not None else "REPLY"
        if quote_scope == "pending_rom":
            return cls._makeUrgency(
                f"[QUOTE IN PROGRESS {age_tag}]",
                "info",
                False,
                False,
                False,
                60,
            )
        return cls._makeUrgency(
            f"[AWAITING {age_tag}]", "neutral", False, False, False, 65
        )

    format_money = formatMoney
    format_variance = formatVariance
    is_capex_item = isCapexItem
    parse_fallback_date_ts = parseDateTs
    compute_thread_timing = computeTiming
    extract_numeric_quote = numericQuote
    extract_item_quotes_map = itemQuotesMap
    infer_quote_scope = inferScope
    classify_vendor_urgency = classifyUrgency
