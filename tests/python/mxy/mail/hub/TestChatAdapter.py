"""Unit tests for mxy.mail.hub.ChatAdapter."""

import json
from pathlib import Path
import tempfile
import types
import unittest

from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import hub  # Adapter, ChatAdapter


def _makePaths(root: Path) -> core.Paths:
    """Create isolated workspace Paths rooted inside TemporaryDirectory."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    return paths


def _makeEnvelope(
    envelope_id: str = "env-001",
    direction: str = "inbound",
    subject: str = "Site Update",
    body: str = "Confirmed transformer pad dimensions.",
) -> types.SimpleNamespace:
    """Build deterministic MessageEnvelope-compatible fixture."""
    return types.SimpleNamespace(
        envelope_id=envelope_id,
        project_slug="demo",
        contact_key="person__dana_lee",
        thread_key="demo:person__dana_lee",
        channel="whatsapp",
        direction=direction,
        sender_handle="+14035550101",
        subject=subject,
        body=body,
        timestamp="2026-12-07T16:00:00Z",
    )


class TestChatAdapter(unittest.TestCase):
    """Verify Workspace domain gates, config/env resolution, and Cards v2."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_resolveAccountEmail_arg(self) -> None:
        """Verify explicit account_email overrides config, file, and env."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            paths.configPath.write_text(
                json.dumps({"gmail_user": "disk@example.com"}),
                encoding="utf-8",
            )
            cfg = core.ProjectConfig.fromDict(
                {"project_slug": "demo", "gmail_user": "cfg@example.com"},
                domain_project="demo",
            )
            resolved = hub.ChatAdapter.resolveAccountEmail(
                paths=paths,
                account_email="arg@example.com",
                config=cfg,
                environ={"WMC_GCHAT_ACCOUNT_EMAIL": "env@example.com"},
            )
            self.assertEqual(resolved, "arg@example.com")

    def test_resolveAccountEmail_config(self) -> None:
        """Verify ProjectConfig.gmail_user resolves ahead of disk and env."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            paths.configPath.write_text(
                json.dumps({"gmail_user": "disk@example.com"}),
                encoding="utf-8",
            )
            cfg = core.ProjectConfig.fromDict(
                {"project_slug": "demo", "gmail_user": "cfg@example.com"},
                domain_project="demo",
            )
            adapter = hub.ChatAdapter(
                paths,
                space_name="AAA123",
                config=cfg,
                environ={"WMC_GCHAT_ACCOUNT_EMAIL": "env@example.com"},
            )
            self.assertEqual(adapter.account_email, "cfg@example.com")

    def test_resolveAccountEmail_disk(self) -> None:
        """Verify on-disk rfq_config.json gmail_user resolves before env."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            paths.configPath.write_text(
                json.dumps({"gmail_user": "disk@example.com"}),
                encoding="utf-8",
            )
            adapter = hub.ChatAdapter(
                paths,
                space_name="AAA123",
                environ={"WMC_GCHAT_ACCOUNT_EMAIL": "env@example.com"},
            )
            self.assertEqual(adapter.account_email, "disk@example.com")

    def test_resolveAccountEmail_env(self) -> None:
        """Verify WMC_GCHAT_ACCOUNT_EMAIL and WMC_RFQ_ACCOUNT_EMAIL fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter1 = hub.ChatAdapter(
                paths,
                space_name="AAA123",
                environ={
                    "WMC_GCHAT_ACCOUNT_EMAIL": "gchat@example.com",
                    "WMC_RFQ_ACCOUNT_EMAIL": "rfq@example.com",
                },
            )
            self.assertEqual(adapter1.account_email, "gchat@example.com")

            adapter2 = hub.ChatAdapter(
                paths,
                space_name="AAA123",
                environ={"WMC_RFQ_ACCOUNT_EMAIL": "rfq@example.com"},
            )
            self.assertEqual(adapter2.account_email, "rfq@example.com")

    def test_resolveAccountEmail_empty(self) -> None:
        """Verify omitted account_email fails closed with PermissionError."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            self.assertEqual(
                hub.ChatAdapter.resolveAccountEmail(paths=paths, environ={}),
                "",
            )
            with self.assertRaises(PermissionError):
                hub.ChatAdapter(paths, space_name="AAA123", environ={})

    def test_supportsAccount(self) -> None:
        """Verify Workspace accounts pass and consumer Gmail fails."""
        self.assertTrue(issubclass(hub.ChatAdapter, hub.Adapter))
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter = hub.ChatAdapter(
                paths,
                account_email="ops@example.com",
                space_name="AAA123",
                environ={},
            )
            self.assertTrue(adapter.supportsAccount())
            self.assertTrue(adapter.supportsAccount("team@example.com"))
            self.assertFalse(adapter.supportsAccount("user@gmail.com"))
            self.assertFalse(adapter.supportsAccount("user@googlemail.com"))

            with self.assertRaises(PermissionError):
                hub.ChatAdapter(
                    paths,
                    account_email="consumer@gmail.com",
                    space_name="AAA123",
                    environ={},
                )

    def test_loadBindings(self) -> None:
        """Verify empty and malformed binding files return an empty dict."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter = hub.ChatAdapter(
                paths,
                account_email="ops@example.com",
                space_name="AAA123",
                environ={},
            )
            self.assertEqual(adapter.loadBindings(), {})
            adapter.threadsPath.parent.mkdir(parents=True, exist_ok=True)
            adapter.threadsPath.write_text('{"threads": []}', encoding="utf-8")
            self.assertEqual(adapter.loadBindings(), {})

    def test_resolveThreadKey(self) -> None:
        """Verify deterministic threadKey fallback when no binding exists."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter = hub.ChatAdapter(
                paths,
                account_email="ops@example.com",
                space_name="AAA123",
                environ={},
            )
            self.assertEqual(
                adapter.resolveThreadKey(_makeEnvelope()),
                "metacomm-demo-person__dana_lee",
            )

    def test_buildTargetUrl_webhook(self) -> None:
        """Verify webhook URL preserves query params and adds reply option."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter = hub.ChatAdapter(
                paths,
                account_email="ops@example.com",
                webhook_url=(
                    "https://chat.googleapis.com/v1/spaces/S1/"
                    "messages?key=K1&token=T1"
                ),
                environ={},
            )
            wh_url, wh_hdrs = adapter.buildTargetUrl()
            self._assertHas("key=K1", wh_url)
            self._assertHas("token=T1", wh_url)
            self._assertHas(
                "messageReplyOption=REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD",
                wh_url,
            )
            self._assertHas("application/json", wh_hdrs["Content-Type"])

    def test_buildTargetUrl_space(self) -> None:
        """Verify REST space URL includes spaces/ prefix and Bearer header."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter = hub.ChatAdapter(
                paths,
                account_email="ops@example.com",
                space_name="AAA123",
                bearer_token="tok-xyz",
                environ={},
            )
            sp_url, sp_hdrs = adapter.buildTargetUrl()
            self._assertHas("spaces/AAA123/messages", sp_url)
            self._assertHas(
                "messageReplyOption=REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD",
                sp_url,
            )
            self.assertEqual(sp_hdrs["Authorization"], "Bearer tok-xyz")

    def test_buildTargetUrl_missing(self) -> None:
        """Verify ValueError when neither webhook_url nor space_name is set."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter = hub.ChatAdapter(
                paths, account_email="ops@example.com", environ={}
            )
            with self.assertRaises(ValueError):
                adapter.buildTargetUrl()

    def test_buildCardPayload(self) -> None:
        """Verify Cards v2 payload encodes contact name, subject, and tier."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter = hub.ChatAdapter(
                paths,
                account_email="ops@example.com",
                space_name="AAA123",
                environ={},
            )
            card = adapter.buildCardPayload(
                _makeEnvelope("env-002", direction="outbound"),
                contact={"name": "Dana Lee", "opsec_tier": 2},
            )
            self._assertHas("[OUTBOUND WHATSAPP] Dana Lee:", card["text"])
            self.assertEqual(
                card["thread"]["threadKey"], "metacomm-demo-person__dana_lee"
            )
            self.assertEqual(card["cardsV2"][0]["cardId"], "mc-env-002")

    def test_publishEnvelope_persist(self) -> None:
        """Verify publishEnvelope posts Cards v2 and reuses saved thread."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            calls: list = []

            def _fakeTransport(url, body, hdrs):
                calls.append((url, body, hdrs))
                return (
                    200,
                    {
                        "name": "spaces/AAA123/messages/M1",
                        "thread": {"name": "spaces/AAA123/threads/T99"},
                    },
                )

            adapter = hub.ChatAdapter(
                paths,
                account_email="ops@example.com",
                space_name="spaces/AAA123",
                http_transport=_fakeTransport,
                environ={},
            )
            res1 = adapter.publishEnvelope(
                _makeEnvelope("env-001"),
                contact={"name": "Dana Lee", "opsec_tier": 1},
            )
            self.assertTrue(res1["ok"])
            self.assertEqual(res1["thread_name"], "spaces/AAA123/threads/T99")
            self.assertTrue(adapter.threadsPath.is_file())

            env2 = _makeEnvelope("env-002", direction="outbound")
            card2 = adapter.buildCardPayload(
                env2, contact={"name": "Dana Lee", "opsec_tier": 1}
            )
            self.assertEqual(
                card2["thread"]["name"], "spaces/AAA123/threads/T99"
            )
            res2 = adapter.publishEnvelope(env2)
            self.assertTrue(res2["ok"])
            self.assertEqual(len(calls), 2)

    def test_publishEnvelope_error(self) -> None:
        """Verify publishEnvelope raises RuntimeError on non-2xx HTTP code."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _makePaths(Path(tmp).resolve())
            adapter = hub.ChatAdapter(
                paths,
                account_email="ops@example.com",
                space_name="AAA123",
                http_transport=lambda _u, _b, _h: (403, {"error": "denied"}),
                environ={},
            )
            with self.assertRaises(RuntimeError):
                adapter.publishEnvelope(_makeEnvelope())


if __name__ == "__main__":
    unittest.main()
