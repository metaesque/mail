"""Self-hosted web switchboard feed adapter with Telegram and Discord relays."""

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
import urllib.parse

from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import core  # Paths

from .Adapter import Adapter
from .MessageEnvelope import MessageEnvelope

HttpTransportFn = Callable[
    [str, Dict[str, Any], Dict[str, str]], Tuple[int, Dict[str, Any]]
]


class WebAdapter(Adapter):
    """Persists unified web-hub thread feeds and relays to Telegram/Discord."""

    ADAPTER_KIND = "metacomm_web_hub"
    FEED_REL_PATH = "metacomm/web_hub_feed.json"
    TELEGRAM_API_BASE = "https://api.telegram.org"

    def __init__(
        self,
        paths: core.Paths,
        account_email: str = "",
        telegram_bot_token: str = "",
        telegram_chat_id: str = "",
        telegram_topics: Optional[Mapping[str, int]] = None,
        discord_webhook_url: str = "",
        http_transport: Optional[HttpTransportFn] = None,
    ) -> None:
        """Bind workspace paths, operator account, and optional bot relays."""
        super().__init__(account_email=account_email)
        self.paths = paths
        self.telegram_bot_token = str(telegram_bot_token or "").strip()
        self.telegram_chat_id = str(telegram_chat_id or "").strip()
        self.telegram_topics: Dict[str, int] = {
            str(k): int(v) for k, v in (telegram_topics or {}).items()
        }
        self.discord_webhook_url = str(discord_webhook_url or "").strip()
        self._http_transport: HttpTransportFn = http_transport or (
            lambda url, body, hdrs: self.postJson(url, body, hdrs)
        )

    @property
    def feedPath(self) -> Path:
        """Return canonical path to project/data/mail/metacomm/web_hub_feed.json."""
        return self.paths.domain_rfq_dir / self.FEED_REL_PATH

    def supportsAccount(self, account_email: Optional[str] = None) -> bool:
        """Return True for consumer Gmail, Workspace, and offline accounts."""
        _ = account_email
        return True

    def loadFeed(self) -> Dict[str, Any]:
        """Load persisted web-hub feed cards and per-thread relay bindings."""
        p = self.feedPath
        if not p.is_file():
            return {"threads": {}, "cards": []}
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, Mapping):
            return {"threads": {}, "cards": []}
        threads = raw.get("threads")
        cards = raw.get("cards")
        return {
            "threads": dict(threads) if isinstance(threads, Mapping) else {},
            "cards": (
                [dict(c) for c in cards if isinstance(c, Mapping)]
                if isinstance(cards, list)
                else []
            ),
        }

    @staticmethod
    def formatCard(
        envelope: MessageEnvelope,
        contact: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Build a sanitized web-hub card dictionary from envelope metadata."""
        c_info = dict(contact or {})
        return {
            "envelope_id": envelope.envelope_id,
            "project_slug": envelope.project_slug,
            "thread_key": envelope.thread_key,
            "contact_key": envelope.contact_key,
            "contact_name": str(c_info.get("name") or envelope.contact_key),
            "channel": envelope.channel,
            "direction": envelope.direction,
            "sender_handle": envelope.sender_handle,
            "recipient_handle": envelope.recipient_handle,
            "opsec_tier": int(c_info.get("opsec_tier", 1)),
            "quarantined": envelope.quarantined,
            "subject": envelope.subject,
            "body": envelope.body,
            "timestamp": envelope.timestamp,
        }

    def buildTelegramReq(
        self, card: Mapping[str, Any]
    ) -> Optional[Tuple[str, Dict[str, Any]]]:
        """Build Telegram Bot sendMessage URL and JSON body when configured."""
        if not self.telegram_bot_token or not self.telegram_chat_id:
            return None
        url = (
            f"{self.TELEGRAM_API_BASE}/bot{self.telegram_bot_token}/sendMessage"
        )
        badge = "IN" if card["direction"] == "inbound" else "OUT"
        chan_up = str(card["channel"]).upper()
        lines = [
            f"[{badge} {chan_up} | T{card['opsec_tier']}] "
            f"{card['contact_name']}",
            f"Thread: {card['thread_key']}",
        ]
        if card.get("subject"):
            lines.append(f"Subject: {card['subject']}")
        lines.append(str(card["body"]))
        payload: Dict[str, Any] = {
            "chat_id": self.telegram_chat_id,
            "text": "\n".join(lines),
        }
        tkey = str(card["thread_key"])
        if tkey in self.telegram_topics:
            payload["message_thread_id"] = int(self.telegram_topics[tkey])
        return url, payload

    def buildDiscordReq(
        self, card: Mapping[str, Any], discord_thread_id: str = ""
    ) -> Optional[Tuple[str, Dict[str, Any]]]:
        """Build Discord webhook URL and JSON body with thread isolation."""
        if not self.discord_webhook_url:
            return None
        parts = urllib.parse.urlsplit(self.discord_webhook_url)
        q_dict = dict(
            urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        )
        q_dict["wait"] = "true"
        if discord_thread_id:
            q_dict["thread_id"] = str(discord_thread_id)
        url = urllib.parse.urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                parts.path,
                urllib.parse.urlencode(q_dict),
                parts.fragment,
            )
        )
        badge = "INBOUND" if card["direction"] == "inbound" else "OUTBOUND"
        chan_up = str(card["channel"]).upper()
        payload: Dict[str, Any] = {
            "content": f"{badge} {chan_up}",
            "embeds": [
                {
                    "title": str(card.get("subject") or card["thread_key"]),
                    "description": str(card["body"]),
                }
            ],
        }
        if not discord_thread_id:
            payload["thread_name"] = (
                f"{card['project_slug']}-{card['contact_key']}"
            )[:96]
        return url, payload

    def _dispatchRelays(
        self, card: Mapping[str, Any], t_meta: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Dispatch optional Telegram/Discord relays and update thread meta."""
        relays: List[Dict[str, Any]] = []
        hdrs = {"Content-Type": "application/json; charset=utf-8"}

        tg_req = self.buildTelegramReq(card)
        if tg_req is not None:
            tg_code, _tg_resp = self._http_transport(tg_req[0], tg_req[1], hdrs)
            if tg_code < 200 or tg_code >= 300:
                raise RuntimeError(
                    f"Telegram relay failed with HTTP {tg_code}"
                )
            relays.append({"relay": "telegram", "status_code": tg_code})

        dc_req = self.buildDiscordReq(
            card, discord_thread_id=str(t_meta.get("discord_thread_id") or "")
        )
        if dc_req is not None:
            dc_code, dc_resp = self._http_transport(dc_req[0], dc_req[1], hdrs)
            if dc_code < 200 or dc_code >= 300:
                raise RuntimeError(f"Discord relay failed with HTTP {dc_code}")
            if isinstance(dc_resp, Mapping) and dc_resp.get("channel_id"):
                t_meta["discord_thread_id"] = str(dc_resp["channel_id"])
            relays.append({"relay": "discord", "status_code": dc_code})
        return relays

    def publishEnvelope(
        self,
        envelope: MessageEnvelope,
        contact: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Persist card to web_hub_feed.json idempotently and trigger relays."""
        feed = self.loadFeed()
        cards: List[Dict[str, Any]] = feed["cards"]
        threads: Dict[str, Any] = feed["threads"]

        if any(c.get("envelope_id") == envelope.envelope_id for c in cards):
            return {
                "ok": True,
                "adapter": self.ADAPTER_KIND,
                "duplicate": True,
                "thread_key": envelope.thread_key,
                "feed_path": str(self.feedPath),
                "relays": [],
            }

        card = self.formatCard(envelope, contact=contact)
        t_meta = dict(threads.get(envelope.thread_key) or {})
        relays = self._dispatchRelays(card, t_meta)

        t_meta["contact_key"] = envelope.contact_key
        t_meta["contact_name"] = card["contact_name"]
        t_meta["updated_at"] = envelope.timestamp
        t_meta["card_count"] = int(t_meta.get("card_count", 0)) + 1
        threads[envelope.thread_key] = t_meta
        cards.append(card)
        afw_obj = getattr(workspace, "AtomicFileWriter")
        writer = getattr(afw_obj, "AtomicFileWriter", afw_obj)
        writer.write_json_atomic(
            self.feedPath, {"threads": threads, "cards": cards}
        )
        return {
            "ok": True,
            "adapter": self.ADAPTER_KIND,
            "duplicate": False,
            "thread_key": envelope.thread_key,
            "feed_path": str(self.feedPath),
            "relays": relays,
        }
