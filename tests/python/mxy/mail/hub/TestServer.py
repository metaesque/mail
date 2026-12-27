"""Unit tests for mxy.mail.hub.Server."""

import hashlib
import hmac
import json
from pathlib import Path
import tempfile
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple
import unittest

from mxy.mail import catalog  # ContactDir, ContactUpserter
from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import hub  # MessageEnvelope, Server, ThreadRouter


class _StubAuth:
    """Deterministic in-memory token authenticator for Server RBAC tests."""

    def __init__(self, tokens: Mapping[str, Dict[str, Any]]) -> None:
        """Bind bearer-token map to authenticated principal payloads."""
        self._tokens = dict(tokens)

    def authenticateRequest(
        self,
        headers: Optional[Mapping[str, str]] = None,
        query_params: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Resolve Authorization bearer token or return anonymous principal."""
        _ = query_params
        hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        raw_auth = hdrs.get("authorization", "").strip()
        if raw_auth.lower().startswith("bearer "):
            tok = raw_auth.split(" ", 1)[1].strip()
            if tok == "expired":
                raise PermissionError("Expired token.")
            if tok in self._tokens:
                return dict(self._tokens[tok])
        return {"authenticated": False, "roles": ("public",), "sub": ""}

    authenticate_request = authenticateRequest


def _decode(
    resp: Tuple[int, Dict[str, str], Iterator[bytes]],
) -> Tuple[int, Dict[str, str], Dict[str, Any]]:
    """Consume response chunks and decode JSON body."""
    code, hdrs, chunks = resp
    body = b"".join(chunks).decode("utf-8")
    parsed = json.loads(body) if body.strip() else {}
    return code, hdrs, parsed


def _makeServer(
    root: Path,
    webhook_secret: str = "hook-secret",
    sent_log: Optional[List[str]] = None,
) -> hub.Server:
    """Build Paths, ContactDir, ThreadRouter, and Server in TempDir."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    web_dir = root / "mail" / "web"
    web_dir.mkdir(parents=True, exist_ok=True)
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Initiative",
                "gmail_user": "alex@example.com",
                "forbidden_outbound_substrings": ["ClassifiedGpu"],
                "contact_categories": {
                    "advisor": {"mode": "outreach", "opsec_tier": 2}
                },
            }
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project="demo")
    upserter = catalog.ContactUpserter(paths, config=cfg)
    upserter.upsertContact(
        category="advisor",
        name="Dana Lee",
        emails=["dana@advisor.test"],
        phones="403-555-0101",
    )
    c_dir = catalog.ContactDir(paths, config=cfg, upsert_mgr=upserter)
    c_dir.upsertHandles(
        "person__dana_lee",
        handles={"whatsapp": "+14035550101"},
        preferred_channel="whatsapp",
    )

    def _sender(
        env: hub.MessageEnvelope, _contact: Dict[str, Any]
    ) -> Optional[str]:
        if sent_log is not None:
            sent_log.append(env.recipient_handle)
        return "ext-sent-1"

    router = hub.ThreadRouter(
        paths,
        config=cfg,
        directory=c_dir,
        outbound_sender=_sender,
        clock_fn=lambda: 1765000000.0,
    )
    auth = _StubAuth(
        {
            "adv-tok": {
                "authenticated": True,
                "roles": ("advisor",),
                "sub": "adv@example.com",
                "auth_method": "bearer",
            },
            "op-tok": {
                "authenticated": True,
                "roles": ("operator",),
                "sub": "op@example.com",
                "auth_method": "bearer",
            },
            "preview-tok": {
                "authenticated": True,
                "roles": ("operator",),
                "sub": "op@example.com",
                "auth_method": "preview_token",
            },
        }
    )
    return hub.Server(
        paths,
        config=cfg,
        router=router,
        auth=auth,
        webhook_secret=webhook_secret,
        web_root=web_dir,
        clock_fn=lambda: 1765000000.0,
    )


class TestServer(unittest.TestCase):
    """Verify webhooks, HMAC signatures, RBAC endpoints, and Borg routes."""

    def test_defaultActions(self) -> None:
        """Verify defaultActions builds three root-only CLI descriptors."""
        actions = hub.Server.defaultActions("demo", Path("/tmp/ws"))
        self.assertEqual(len(actions), 3)
        ids = [a["id"] for a in actions]
        self.assertEqual(
            ids,
            [
                "rfq_auto_cycle",
                "rfq_apply_draft_output",
                "rfq_refresh_cockpit",
            ],
        )
        self.assertEqual(actions[0]["write_roles"], ("root",))

    def test_defaultPolicy(self) -> None:
        """Verify defaultPolicy separates advisor read from operator write."""
        policy = hub.Server.defaultPolicy("alex@example.com")
        self.assertTrue(
            policy.can_read(("advisor",), hub.Server.READ_SCOPE)
        )
        self.assertFalse(
            policy.can_write(("advisor",), hub.Server.WRITE_SCOPE)
        )
        self.assertTrue(
            policy.can_write(("operator",), hub.Server.WRITE_SCOPE)
        )

    def test_resolvePort(self) -> None:
        """Verify PORT env validation falls back to 7703 on invalid values."""
        self.assertEqual(hub.Server.resolvePort({}), 7703)
        self.assertEqual(hub.Server.resolvePort({"PORT": "8088"}), 8088)
        self.assertEqual(hub.Server.resolvePort({"PORT": "99999"}), 7703)
        self.assertEqual(hub.Server.resolvePort({"PORT": "bad"}), 7703)

    def test_verifySignature(self) -> None:
        """Verify webhook shared token, HMAC-SHA256, and open mode."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            srv = _makeServer(root, webhook_secret="top-secret")
            body = b'{"from":"+14035550101","text":"hi"}'
            self.assertFalse(srv.verifySignature({}, body))
            self.assertTrue(
                srv.verifySignature({"X-MetaComm-Token": "top-secret"}, body)
            )
            digest = hmac.new(
                b"top-secret", body, hashlib.sha256
            ).hexdigest()
            self.assertTrue(
                srv.verifySignature(
                    {"X-OpenClaw-Signature": f"sha256={digest}"}, body
                )
            )
            self.assertFalse(
                srv.verifySignature(
                    {"X-OpenClaw-Signature": "sha256=deadbeef"}, body
                )
            )
            open_srv = _makeServer(root, webhook_secret="")
            self.assertTrue(open_srv.verifySignature({}, body))

    def test_dispatchRequest_webhook(self) -> None:
        """Verify Borg healthz delegation and webhook routing vs quarantine."""
        with tempfile.TemporaryDirectory() as tmp:
            srv = _makeServer(Path(tmp).resolve(), webhook_secret="sec")
            c_h, _, health = _decode(srv.dispatchRequest("GET", "/healthz"))
            self.assertEqual(c_h, 200)
            self.assertTrue(health["ok"])

            raw_ok = json.dumps(
                {"from": "403-555-0101", "text": "Confirmed.", "id": "w1"}
            ).encode("utf-8")
            c_unauth, _, _ = _decode(
                srv.dispatchRequest(
                    "POST", "/api/metacomm/webhook/whatsapp", {}, raw_ok
                )
            )
            self.assertEqual(c_unauth, 401)

            hdr = {"X-MetaComm-Token": "sec"}
            c_ok, _, res_ok = _decode(
                srv.dispatchRequest(
                    "POST", "/api/metacomm/webhook/whatsapp", hdr, raw_ok
                )
            )
            self.assertEqual(c_ok, 200)
            self.assertEqual(res_ok["ingest"]["status"], "routed")
            self.assertIsNotNone(res_ok["hub"])

            raw_quar = json.dumps(
                {"from": "587-555-0199", "text": "Unknown", "id": "w2"}
            ).encode("utf-8")
            c_q, _, res_q = _decode(
                srv.dispatchRequest(
                    "POST", "/api/metacomm/webhook/sms", hdr, raw_quar
                )
            )
            self.assertEqual(c_q, 200)
            self.assertTrue(res_q["ingest"]["quarantined"])
            self.assertIsNone(res_q["hub"])

            c_bad, _, _ = _decode(
                srv.dispatchRequest(
                    "POST", "/api/metacomm/webhook/sms", hdr, b"[1,2]"
                )
            )
            self.assertEqual(c_bad, 400)

    def test_dispatchRequest_threads(self) -> None:
        """Verify RBAC read gates on thread list and single-thread endpoints."""
        with tempfile.TemporaryDirectory() as tmp:
            srv = _makeServer(Path(tmp).resolve(), webhook_secret="")
            srv.dispatchRequest(
                "POST",
                "/api/metacomm/webhook/whatsapp",
                {},
                json.dumps(
                    {"from": "403-555-0101", "text": "Hello", "id": "m1"}
                ).encode("utf-8"),
            )
            c_anon, _, _ = _decode(
                srv.dispatchRequest("GET", "/api/metacomm/threads")
            )
            self.assertEqual(c_anon, 401)
            c_exp, _, _ = _decode(
                srv.dispatchRequest(
                    "GET",
                    "/api/metacomm/threads",
                    {"Authorization": "Bearer expired"},
                )
            )
            self.assertEqual(c_exp, 401)

            adv_hdr = {"Authorization": "Bearer adv-tok"}
            c_list, _, listed = _decode(
                srv.dispatchRequest("GET", "/api/metacomm/threads", adv_hdr)
            )
            self.assertEqual(c_list, 200)
            self.assertEqual(len(listed["threads"]), 1)

            c_one, _, single = _decode(
                srv.dispatchRequest(
                    "GET",
                    "/api/metacomm/threads/person__dana_lee",
                    adv_hdr,
                )
            )
            self.assertEqual(c_one, 200)
            self.assertEqual(
                single["thread"]["contact_key"], "person__dana_lee"
            )
            c_404, _, _ = _decode(
                srv.dispatchRequest(
                    "GET", "/api/metacomm/threads/missing", adv_hdr
                )
            )
            self.assertEqual(c_404, 404)

    def test_dispatchRequest_writes(self) -> None:
        """Verify RBAC write gates across stage, approve, and reject POSTs."""
        sent_log: List[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            srv = _makeServer(
                Path(tmp).resolve(), webhook_secret="", sent_log=sent_log
            )
            stg_body = json.dumps(
                {
                    "contact_key": "person__dana_lee",
                    "body": "See you Tuesday.",
                }
            ).encode("utf-8")
            adv_hdr = {"Authorization": "Bearer adv-tok"}
            c_forbid, _, _ = _decode(
                srv.dispatchRequest(
                    "POST", "/api/metacomm/stage", adv_hdr, stg_body
                )
            )
            self.assertEqual(c_forbid, 403)

            prev_hdr = {"Authorization": "Bearer preview-tok"}
            c_prev, _, _ = _decode(
                srv.dispatchRequest(
                    "POST", "/api/metacomm/stage", prev_hdr, stg_body
                )
            )
            self.assertEqual(c_prev, 403)

            op_hdr = {"Authorization": "Bearer op-tok"}
            c_stg, _, stg_res = _decode(
                srv.dispatchRequest(
                    "POST", "/api/metacomm/stage", op_hdr, stg_body
                )
            )
            self.assertEqual(c_stg, 200)
            sid = stg_res["staged"]["stage_id"]

            c_app, _, app_res = _decode(
                srv.dispatchRequest(
                    "POST",
                    "/api/metacomm/approve",
                    op_hdr,
                    json.dumps({"stage_id": sid}).encode("utf-8"),
                )
            )
            self.assertEqual(c_app, 200)
            self.assertEqual(app_res["result"]["status"], "sent")
            self.assertEqual(sent_log, ["+14035550101"])

            _, _, stg2 = _decode(
                srv.dispatchRequest(
                    "POST", "/api/metacomm/stage", op_hdr, stg_body
                )
            )
            c_rej, _, rej_res = _decode(
                srv.dispatchRequest(
                    "POST",
                    "/api/metacomm/reject",
                    op_hdr,
                    json.dumps(
                        {
                            "stage_id": stg2["staged"]["stage_id"],
                            "reason": "Hold",
                        }
                    ).encode("utf-8"),
                )
            )
            self.assertEqual(c_rej, 200)
            self.assertEqual(rej_res["staged"]["status"], "REJECTED")

    def test_createHttpServer(self) -> None:
        """Verify createHttpServer constructs server without binding socket."""
        with tempfile.TemporaryDirectory() as tmp:
            srv = _makeServer(Path(tmp).resolve())
            httpd = srv.createHttpServer(
                host="127.0.0.1", port=7703, bind_and_activate=False
            )
            try:
                self.assertEqual(httpd.server_address, ("127.0.0.1", 7703))
            finally:
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
