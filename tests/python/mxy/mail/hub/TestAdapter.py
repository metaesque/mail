"""Unit tests for mxy.mail.hub.Adapter account guards and HTTP transport."""

import io
from pathlib import Path
import tempfile
from typing import Any, Dict, Mapping, Optional
import unittest
from unittest import mock
import urllib.error

from mxy.mail import hub  # Adapter, MessageEnvelope


class _WorkspaceStub(hub.Adapter):
    """Concrete Adapter subclass accepting strictly Workspace accounts."""

    ADAPTER_KIND = "workspace_stub"

    def supportsAccount(self, account_email: Optional[str] = None) -> bool:
        """Accept strictly Google Workspace accounts."""
        target = self.account_email if account_email is None else account_email
        return self.isWorkspaceAccount(target)

    def publishEnvelope(
        self,
        envelope: hub.MessageEnvelope,
        contact: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Return synthetic publish receipt dictionary."""
        _ = contact
        return {"ok": True, "thread_key": envelope.thread_key}


class TestAdapter(unittest.TestCase):
    """Verify domain classification, account assertions, and HTTP POST."""

    def test_normalizeEmail(self) -> None:
        """Verify display-name parsing and whitespace rejection."""
        self.assertEqual(
            hub.Adapter.normalizeEmail("Wade Holst <Wade@Hq.Example.COM>"),
            "wade@hq.example.com",
        )
        self.assertEqual(hub.Adapter.normalizeEmail("not an email"), "")

    def test_extractDomain(self) -> None:
        """Verify lowercase domain extraction and invalid address handling."""
        self.assertEqual(
            hub.Adapter.extractDomain("Wade@Hq.Example.com"), "hq.example.com"
        )
        self.assertEqual(hub.Adapter.extractDomain("not-an-email"), "")
        self.assertEqual(hub.Adapter.extractDomain("user@localhost"), "")

    def test_isConsumerAccount(self) -> None:
        """Verify gmail.com and googlemail.com are classified as consumer."""
        self.assertTrue(hub.Adapter.isConsumerAccount("user@gmail.com"))
        self.assertTrue(hub.Adapter.isConsumerAccount("u@googlemail.com"))
        self.assertFalse(hub.Adapter.isConsumerAccount("wade@hq.example.com"))

    def test_isWorkspaceAccount(self) -> None:
        """Verify custom domains are eligible and consumer/blank rejected."""
        self.assertTrue(hub.Adapter.isWorkspaceAccount("wade@hq.example.com"))
        self.assertFalse(hub.Adapter.isWorkspaceAccount("user@gmail.com"))
        self.assertFalse(hub.Adapter.isWorkspaceAccount(""))

    def test_selectAdapterKind(self) -> None:
        """Verify Workspace accounts choose Chat and consumer chooses web."""
        self.assertEqual(
            hub.Adapter.selectAdapterKind("wade@hq.example.com"),
            "google_chat_workspace",
        )
        self.assertEqual(
            hub.Adapter.selectAdapterKind("user@gmail.com"),
            "metacomm_web_hub",
        )

    def test_assertSupported(self) -> None:
        """Verify assertSupported returns normalized email or raises error."""
        base = hub.Adapter("wade@hq.example.com")
        self.assertEqual(base.adapterKind, "base")
        self.assertEqual(base.assertSupported(), "wade@hq.example.com")

        stub = _WorkspaceStub("wade@hq.example.com")
        self.assertEqual(stub.assertSupported(), "wade@hq.example.com")
        with self.assertRaises(PermissionError):
            stub.assertSupported("consumer@gmail.com")

    def test_publishEnvelope(self) -> None:
        """Verify base raises NotImplementedError and subclass dispatches."""
        base = hub.Adapter("wade@hq.example.com")
        env = hub.MessageEnvelope.createOutbound(
            project_slug="hcip",
            channel="email",
            sender_handle="wade@hq.example.com",
            recipient_handle="rep@finning.com",
            contact_key="01_CHP__Finning",
            body="Hello",
        )
        with self.assertRaises(NotImplementedError):
            base.publishEnvelope(env)

        stub = _WorkspaceStub("wade@hq.example.com")
        receipt = stub.publishEnvelope(env)
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["thread_key"], env.thread_key)

    def test_postJson_ok(self) -> None:
        """Verify postJson parses 200 JSON responses cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            _ = Path(tmp).resolve()
            fake_resp = mock.MagicMock()
            fake_resp.status = 200
            fake_resp.read.return_value = b'{"sent": true}'
            fake_resp.__enter__.return_value = fake_resp
            fake_opener = mock.MagicMock()
            fake_opener.open.return_value = fake_resp

            with mock.patch(
                "urllib.request.build_opener", return_value=fake_opener
            ):
                code, body = hub.Adapter.postJson(
                    "http://127.0.0.1:7703/hook",
                    {"ping": 1},
                    headers={"X-Test": "1"},
                )
            self.assertEqual(code, 200)
            self.assertTrue(body["sent"])

    def test_postJson_error(self) -> None:
        """Verify postJson parses HTTPError JSON payloads without raising."""
        fake_opener = mock.MagicMock()
        err = urllib.error.HTTPError(
            url="http://127.0.0.1:7703/hook",
            code=403,
            msg="Forbidden",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b'{"error": "bad_token"}'),
        )
        fake_opener.open.side_effect = err
        with mock.patch(
            "urllib.request.build_opener", return_value=fake_opener
        ):
            err_code, err_body = hub.Adapter.postJson(
                "http://127.0.0.1:7703/hook", {"ping": 1}
            )
        self.assertEqual(err_code, 403)
        self.assertEqual(err_body["error"], "bad_token")


if __name__ == "__main__":
    unittest.main()
