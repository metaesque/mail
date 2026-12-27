"""Unit tests for mxy.mail.hub.WebAdapter."""

from pathlib import Path
import tempfile
from typing import Any, Dict, List, Tuple
import unittest

from mxy.mail import core  # Paths
from mxy.mail import hub  # Adapter, MessageEnvelope, WebAdapter


def _makeEnvelope(
    ext_id: str = "wa-101", body: str = "Confirmed Q1 slot."
) -> hub.MessageEnvelope:
    """Construct a deterministic inbound MessageEnvelope test fixture."""
    return hub.MessageEnvelope.fromWebhook(
        project_slug="demo",
        channel="whatsapp",
        payload={
            "from": "+14035550101",
            "to": "+14035550100",
            "subject": "Site Visit",
            "text": body,
            "id": ext_id,
        },
        contact_key="person__dana_lee",
        now_ts=1765000000.0,
    )


class TestWebAdapter(unittest.TestCase):
    """Verify web-hub feed persistence, deduplication, and bot relays."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_supportsAccount(self) -> None:
        """Verify WebAdapter subclasses Adapter and accepts all accounts."""
        self.assertTrue(issubclass(hub.WebAdapter, hub.Adapter))
        with tempfile.TemporaryDirectory() as tmp:
            paths = core.Paths(
                projects_root=Path(tmp).resolve(), domain_project="demo"
            )
            adapter = hub.WebAdapter(paths, account_email="user@gmail.com")
            self.assertTrue(adapter.supportsAccount("user@gmail.com"))
            self.assertTrue(adapter.supportsAccount("alex@example.com"))
            self.assertTrue(adapter.supportsAccount(""))
            self.assertTrue(
                str(adapter.feedPath).endswith("metacomm/web_hub_feed.json")
            )

    def test_loadFeed(self) -> None:
        """Verify loadFeed returns empty schema when missing or non-dict."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = core.Paths(
                projects_root=Path(tmp).resolve(), domain_project="demo"
            )
            adapter = hub.WebAdapter(paths)
            self.assertEqual(adapter.loadFeed(), {"threads": {}, "cards": []})

            adapter.feedPath.parent.mkdir(parents=True, exist_ok=True)
            adapter.feedPath.write_text("[1, 2, 3]", encoding="utf-8")
            self.assertEqual(adapter.loadFeed(), {"threads": {}, "cards": []})

    def test_formatCard(self) -> None:
        """Verify formatCard projects envelope and contact metadata cleanly."""
        card = hub.WebAdapter.formatCard(
            _makeEnvelope(), contact={"name": "Dana Lee", "opsec_tier": 2}
        )
        self.assertEqual(card["contact_name"], "Dana Lee")
        self.assertEqual(card["opsec_tier"], 2)
        self.assertEqual(card["thread_key"], "demo:person__dana_lee")

    def test_buildTelegramReq(self) -> None:
        """Verify Telegram relay builder returns None unconfigured else POST."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = core.Paths(
                projects_root=Path(tmp).resolve(), domain_project="demo"
            )
            card = hub.WebAdapter.formatCard(
                _makeEnvelope(), contact={"name": "Dana Lee", "opsec_tier": 2}
            )
            self.assertIsNone(hub.WebAdapter(paths).buildTelegramReq(card))

            adapter = hub.WebAdapter(
                paths,
                telegram_bot_token="tok123",
                telegram_chat_id="-100999",
                telegram_topics={"demo:person__dana_lee": 77},
            )
            tg_req = adapter.buildTelegramReq(card)
            assert tg_req is not None
            self.assertTrue(tg_req[0].endswith("/bottok123/sendMessage"))
            self.assertEqual(tg_req[1]["chat_id"], "-100999")
            self.assertEqual(tg_req[1]["message_thread_id"], 77)
            self._assertHas("Dana Lee", tg_req[1]["text"])

    def test_buildDiscordReq(self) -> None:
        """Verify Discord relay builder handles initial and existing threads."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = core.Paths(
                projects_root=Path(tmp).resolve(), domain_project="demo"
            )
            card = hub.WebAdapter.formatCard(
                _makeEnvelope(), contact={"name": "Dana Lee", "opsec_tier": 2}
            )
            self.assertIsNone(hub.WebAdapter(paths).buildDiscordReq(card))

            adapter = hub.WebAdapter(
                paths,
                discord_webhook_url="https://discord.example/api/webhooks/1/abc",
            )
            dc_init = adapter.buildDiscordReq(card)
            assert dc_init is not None
            self._assertHas("wait=true", dc_init[0])
            self.assertEqual(
                dc_init[1]["thread_name"], "demo-person__dana_lee"
            )

            dc_next = adapter.buildDiscordReq(
                card, discord_thread_id="thread-888"
            )
            assert dc_next is not None
            self._assertHas("thread_id=thread-888", dc_next[0])
            self.assertTrue("thread_name" not in dc_next[1])

    def test_publishEnvelope_relays(self) -> None:
        """Verify publishEnvelope persists cards, binds threads, and dedupes."""
        calls: List[Tuple[str, Dict[str, Any]]] = []

        def _fakeHttp(
            url: str, body: Dict[str, Any], _hdrs: Dict[str, str]
        ) -> Tuple[int, Dict[str, Any]]:
            calls.append((url, body))
            if "discord.example" in url:
                return 200, {"channel_id": "dc-thr-55"}
            return 200, {"ok": True}

        with tempfile.TemporaryDirectory() as tmp:
            paths = core.Paths(
                projects_root=Path(tmp).resolve(), domain_project="demo"
            )
            adapter = hub.WebAdapter(
                paths,
                telegram_bot_token="tok123",
                telegram_chat_id="-100999",
                discord_webhook_url="https://discord.example/api/webhooks/1/abc",
                http_transport=_fakeHttp,
            )
            env1 = _makeEnvelope("wa-1", "First message")
            res1 = adapter.publishEnvelope(
                env1, contact={"name": "Dana Lee", "opsec_tier": 1}
            )
            self.assertTrue(res1["ok"])
            self.assertFalse(res1["duplicate"])
            self.assertEqual(len(res1["relays"]), 2)
            self.assertEqual(len(calls), 2)

            dup = adapter.publishEnvelope(env1, contact={"name": "Dana Lee"})
            self.assertTrue(dup["duplicate"])
            self.assertEqual(len(calls), 2)

            env2 = _makeEnvelope("wa-2", "Follow-up reply")
            res2 = adapter.publishEnvelope(env2, contact={"name": "Dana Lee"})
            self.assertFalse(res2["duplicate"])
            self.assertEqual(len(calls), 4)
            self._assertHas("thread_id=dc-thr-55", calls[-1][0])

            feed = adapter.loadFeed()
            self.assertEqual(len(feed["cards"]), 2)
            t_meta = feed["threads"]["demo:person__dana_lee"]
            self.assertEqual(t_meta["card_count"], 2)
            self.assertEqual(t_meta["discord_thread_id"], "dc-thr-55")

    def test_publishEnvelope_error(self) -> None:
        """Verify non-2xx Telegram or Discord status raises RuntimeError."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = core.Paths(
                projects_root=Path(tmp).resolve(), domain_project="demo"
            )
            tg_fail = hub.WebAdapter(
                paths,
                telegram_bot_token="tok",
                telegram_chat_id="1",
                http_transport=lambda _u, _b, _h: (502, {}),
            )
            with self.assertRaises(RuntimeError):
                tg_fail.publishEnvelope(_makeEnvelope("wa-err-1"))

            dc_fail = hub.WebAdapter(
                paths,
                discord_webhook_url="https://discord.example/api/webhooks/1/abc",
                http_transport=lambda _u, _b, _h: (429, {}),
            )
            with self.assertRaises(RuntimeError):
                dc_fail.publishEnvelope(_makeEnvelope("wa-err-2"))


if __name__ == "__main__":
    unittest.main()
