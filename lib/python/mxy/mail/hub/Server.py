"""BorgWebServer-backed MetaComm switchboard HTTP gateway and webhook router."""

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import time
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)
import urllib.parse

from mxy.core import web  # BlobStoreAdapter, BorgWebServer, RolePolicyEngine
from mxy.mail import core  # Paths, ProjectConfig

from .Adapter import Adapter
from .MessageEnvelope import MessageEnvelope
from .ThreadRouter import ThreadRouter
from .WebAdapter import WebAdapter


def _webCls(name: str) -> Any:
    """Resolve a mxy.core.web export whether bound as module or class."""
    obj = getattr(web, name)
    return getattr(obj, name, obj)


class Server:
    """Composes BorgWebServer with webhooks, RBAC thread views, and staging."""

    API_PREFIX = "/api/metacomm/"
    READ_SCOPE = "metacomm:read"
    WRITE_SCOPE = "metacomm:write"
    AUTO_WRITE_SCOPE = "rfq:auto"
    DEFAULT_PORT = 7703

    def __init__(
        self,
        paths: core.Paths,
        config: Optional[core.ProjectConfig] = None,
        router: Optional[ThreadRouter] = None,
        hub_adapter: Optional[Adapter] = None,
        auth: Optional[Any] = None,
        policy: Optional[Any] = None,
        webhook_secret: str = "",
        auth_secret: str = "wmc-metacomm-local-dev-secret",
        web_root: Optional[Path] = None,
        actions: Optional[Sequence[Mapping[str, Any]]] = None,
        cli_runner: Optional[
            Callable[[List[str], float], Tuple[int, str, str]]
        ] = None,
        clock_fn: Callable[[], float] = time.time,
    ) -> None:
        """Bind workspace paths, ThreadRouter, Adapter, and BorgWebServer."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self.router = router or ThreadRouter(
            paths, config=self.config, clock_fn=clock_fn
        )
        self.hub_adapter: Adapter = hub_adapter or WebAdapter(
            paths, account_email=self.config.gmail_user
        )
        self.webhook_secret = str(webhook_secret or "").strip()
        self._clock_fn = clock_fn

        auth_cls = _webCls("OidcAndMagicLinkAuth")
        blob_cls = _webCls("BlobStoreAdapter")
        borg_cls = _webCls("BorgWebServer")
        self.policy = policy or self.defaultPolicy(self.config.gmail_user)
        self.auth = auth or auth_cls(
            secret_key=auth_secret,
            policy=self.policy,
            clock_fn=clock_fn,
            allow_anonymous_public=True,
        )
        resolved_web = (
            Path(web_root).expanduser().resolve()
            if web_root is not None
            else (self.paths.rfq_project_root / "web").resolve()
        )
        resolved_actions = (
            list(actions)
            if actions is not None
            else self.defaultActions(
                self.config.project_slug, self.paths.projects_root
            )
        )
        self.borg = borg_cls(
            project_name="mail",
            projects_root=self.paths.projects_root,
            web_root=resolved_web,
            blob_store=blob_cls(self.paths.domain_rfq_dir),
            auth=self.auth,
            policy=self.policy,
            catalog_items=self._catalogItems(),
            actions=resolved_actions,
            freshness_paths=(
                self.router.ledgerPath,
                self.router.stagingPath,
                self.paths.domain_rfq_dir / "cockpit_summary.json",
                self.paths.domain_rfq_dir / "pending_gemini_cycle.json",
            ),
            cli_runner=cli_runner,
            clock_fn=clock_fn,
        )

    @classmethod
    def _catalogItems(cls) -> List[Dict[str, Any]]:
        """Return RBAC-scoped blob catalog descriptors for BorgWebServer."""
        return [
            {
                "id": "web_hub_feed",
                "path": "metacomm/web_hub_feed.json",
                "title": "MetaComm Web Hub Feed",
                "roles": ["operator", "advisor", "root"],
                "read_scope": cls.READ_SCOPE,
            },
            {
                "id": "outbound_staging",
                "path": "metacomm/outbound_staging.json",
                "title": "MetaComm Outbound Staging Queue",
                "roles": ["operator", "root"],
                "read_scope": cls.READ_SCOPE,
            },
            {
                "id": "cockpit_summary",
                "path": "cockpit_summary.json",
                "title": "Gate-1 Viability Cockpit Summary",
                "roles": ["operator", "advisor", "root"],
                "read_scope": cls.READ_SCOPE,
            },
            {
                "id": "pending_gemini_cycle",
                "path": "pending_gemini_cycle.json",
                "title": "Pending Gemini RFQ Cycle Spec",
                "roles": ["operator", "root"],
                "read_scope": cls.READ_SCOPE,
            },
        ]

    @staticmethod
    def _param(
        name: str,
        flag: str,
        p_type: str,
        default: Any,
        choices: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Build a declarative CLI parameter descriptor for /actionz."""
        spec: Dict[str, Any] = {
            "name": name,
            "flag": flag,
            "type": p_type,
            "default": default,
        }
        if choices is not None:
            spec["choices"] = list(choices)
        return spec

    @classmethod
    def _buildCliAction(
        cls,
        action_id: str,
        title: str,
        description: str,
        timeout_sec: float,
        params: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Construct one root-only run_rfq_auto.py CLI action descriptor."""
        return {
            "id": action_id,
            "title": title,
            "description": description,
            "kind": "cli",
            "bin_script": "run_rfq_auto.py",
            "write_roles": ("root",),
            "write_scope": cls.AUTO_WRITE_SCOPE,
            "timeout_sec": timeout_sec,
            "params": params,
        }

    @classmethod
    def defaultActions(
        cls, project_slug: str, projects_root: Optional[Path] = None
    ) -> List[Dict[str, Any]]:
        """Build root-only /actionz descriptors for auto cycle and cockpit."""
        base = [cls._param("project", "--project", "str", project_slug)]
        if projects_root is not None:
            base.append(
                cls._param(
                    "projects_root", "--projects-root", "str", str(projects_root)
                )
            )
        dry_p = cls._param("dry_run", "--dry-run", "bool", False)
        ov_p = cls._param("overwrite", "--overwrite", "bool", False)
        role_p = cls._param(
            "role", "--role", "str", "root", ["root", "family", "advisor"]
        )
        return [
            cls._buildCliAction(
                "rfq_auto_cycle",
                "Run RFQ Auto Cycle",
                "Sync threads, package cycle JSON, and enqueue Gemini ATTACH.",
                120.0,
                [
                    *base,
                    cls._param("sync", "--sync", "bool", False),
                    cls._param("enqueue", "--enqueue", "bool", True),
                    cls._param("await_ingest", "--await-ingest", "bool", False),
                    ov_p,
                    dry_p,
                ],
            ),
            cls._buildCliAction(
                "rfq_apply_draft_output",
                "Stage Draft Output to Gmail",
                "Validate draft_output.json pre-IMAP, stage drafts, refresh.",
                60.0,
                [
                    *base,
                    cls._param("apply_draft", "--apply-draft", "bool", True),
                    cls._param("draft_file", "--draft-file", "str", None),
                    ov_p,
                    role_p,
                    dry_p,
                ],
            ),
            cls._buildCliAction(
                "rfq_refresh_cockpit",
                "Refresh Viability Cockpit",
                "Rebuild STATUS_DASHBOARD.md and Gate-1 cockpit_summary.json.",
                30.0,
                [
                    *base,
                    cls._param(
                        "refresh_cockpit", "--refresh-cockpit", "bool", True
                    ),
                    role_p,
                    dry_p,
                ],
            ),
        ]

    @classmethod
    def defaultPolicy(cls, root_email: str = "") -> Any:
        """Create default RBAC policy for root, operator, advisor, and public."""
        policy_cls = _webCls("RolePolicyEngine")
        engine = policy_cls(implicit_public_read=False)
        engine.define_role("public", read_scopes=(), write_scopes=())
        engine.define_role(
            "advisor", read_scopes=(cls.READ_SCOPE,), write_scopes=()
        )
        engine.define_role(
            "operator",
            read_scopes=(cls.READ_SCOPE,),
            write_scopes=(cls.WRITE_SCOPE,),
        )
        engine.define_role(
            "root",
            read_scopes=("*", cls.READ_SCOPE),
            write_scopes=("*", cls.WRITE_SCOPE),
        )
        clean_root = Adapter.normalizeEmail(root_email)
        if clean_root:
            engine.bind_user(clean_root, ("root",))
        return engine

    def verifySignature(
        self, headers: Mapping[str, str], raw_body: bytes
    ) -> bool:
        """Verify OpenClaw webhook shared token or HMAC-SHA256 signature."""
        if not self.webhook_secret:
            return True
        norm = {str(k).lower(): str(v) for k, v in headers.items()}
        direct_tok = norm.get("x-metacomm-token", "").strip()
        if direct_tok and hmac.compare_digest(direct_tok, self.webhook_secret):
            return True

        sig_hdr = norm.get("x-openclaw-signature", "").strip()
        if sig_hdr.startswith("sha256="):
            sig_hdr = sig_hdr[len("sha256=") :]
        if not sig_hdr:
            return False
        expected = hmac.new(
            self.webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(sig_hdr.lower(), expected.lower())

    def _authenticate(
        self, headers: Mapping[str, str], query_dict: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Authenticate HTTP request headers and query params via OIDC/token."""
        return self.auth.authenticate_request(
            headers=headers, query_params=query_dict
        )

    def _canRead(self, principal: Mapping[str, Any]) -> bool:
        """Return True when authenticated principal holds metacomm:read scope."""
        if not principal.get("authenticated"):
            return False
        roles = principal.get("roles") or ()
        return "root" in roles or self.policy.can_read(roles, self.READ_SCOPE)

    def _canWrite(self, principal: Mapping[str, Any]) -> bool:
        """Return True when non-preview principal holds metacomm:write scope."""
        if (
            not principal.get("authenticated")
            or principal.get("auth_method") == "preview_token"
        ):
            return False
        roles = principal.get("roles") or ()
        return "root" in roles or self.policy.can_write(roles, self.WRITE_SCOPE)

    @staticmethod
    def _jsonReply(
        status: int, payload: Mapping[str, Any]
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Encode JSON response tuple with Content-Length and CORS headers."""
        raw = (json.dumps(dict(payload), ensure_ascii=False) + "\n").encode(
            "utf-8"
        )
        hdrs = {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(raw)),
            "Access-Control-Allow-Origin": "*",
        }
        return status, hdrs, iter((raw,))

    def _publishToHub(
        self,
        env_dict: Mapping[str, Any],
        dir_dict: Mapping[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Hydrate MessageEnvelope and publish to configured Adapter."""
        env = MessageEnvelope.fromDict(env_dict)
        contact_meta = dir_dict.get(env.contact_key)
        return self.hub_adapter.publishEnvelope(env, contact=contact_meta)

    def _handleWebhook(
        self, channel: str, headers: Mapping[str, str], body: bytes
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Verify webhook signature, ingest inbound payload, and notify hub."""
        if not self.verifySignature(headers, body):
            return self._jsonReply(
                401, {"ok": False, "error": "Invalid webhook signature."}
            )
        try:
            decoded = json.loads(body.decode("utf-8")) if body.strip() else {}
            if not isinstance(decoded, Mapping):
                raise ValueError("Webhook payload must be a JSON object.")
            dir_dict = self.router.directory.buildDir()
            result = self.router.ingestInbound(
                channel, decoded, directory_snapshot=dir_dict
            )
        except ValueError as exc:
            return self._jsonReply(400, {"ok": False, "error": str(exc)})

        hub_receipt: Optional[Dict[str, Any]] = None
        if not result["duplicate"] and not result["quarantined"]:
            hub_receipt = self._publishToHub(result["envelope"], dir_dict)
        return self._jsonReply(
            200, {"ok": True, "ingest": result, "hub": hub_receipt}
        )

    def _handleThreadsGet(
        self,
        subpath: str,
        principal: Mapping[str, Any],
        query_dict: Mapping[str, List[str]],
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Serve RBAC-protected thread list and single-thread JSON endpoints."""
        if not self._canRead(principal):
            code = 401 if not principal.get("authenticated") else 403
            return self._jsonReply(
                code, {"ok": False, "error": "Read access denied."}
            )

        if subpath == "threads":
            inc_q = (query_dict.get("quarantined") or ["0"])[0].lower() in (
                "1",
                "true",
                "yes",
            )
            return self._jsonReply(
                200,
                {
                    "ok": True,
                    "project": self.config.project_slug,
                    "adapter": self.hub_adapter.adapterKind,
                    "threads": self.router.listThreads(
                        include_quarantined=inc_q
                    ),
                },
            )

        target_key = urllib.parse.unquote(subpath[len("threads/") :]).strip("/")
        try:
            thread = self.router.getThread(target_key)
        except KeyError as exc:
            return self._jsonReply(404, {"ok": False, "error": str(exc)})
        return self._jsonReply(200, {"ok": True, "thread": thread})

    def _handleWritePost(
        self, subpath: str, principal: Mapping[str, Any], body: bytes
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Execute RBAC-protected stage, approve, or reject POST mutations."""
        if not self._canWrite(principal):
            code = 401 if not principal.get("authenticated") else 403
            return self._jsonReply(
                code, {"ok": False, "error": "Write access denied."}
            )
        try:
            payload = json.loads(body.decode("utf-8")) if body.strip() else {}
            if not isinstance(payload, Mapping):
                raise ValueError("JSON body must be an object.")
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            return self._jsonReply(400, {"ok": False, "error": str(exc)})

        try:
            if subpath == "stage":
                staged = self.router.stageOutbound(
                    contact_key=str(payload.get("contact_key") or ""),
                    body=str(payload.get("body") or ""),
                    subject=str(payload.get("subject") or ""),
                    channel=payload.get("channel"),
                    profile_id=payload.get("profile_id"),
                )
                return self._jsonReply(200, {"ok": True, "staged": staged})

            if subpath == "approve":
                actor = str(principal.get("sub") or "operator")
                approved = self.router.approveOutbound(
                    stage_id=str(payload.get("stage_id") or ""),
                    approved_by=actor,
                )
                if approved["status"] == "sent" and approved.get("envelope"):
                    self._publishToHub(
                        approved["envelope"],
                        self.router.directory.buildDir(),
                    )
                return self._jsonReply(200, {"ok": True, "result": approved})

            if subpath == "reject":
                rejected = self.router.rejectOutbound(
                    stage_id=str(payload.get("stage_id") or ""),
                    reason=str(payload.get("reason") or ""),
                )
                return self._jsonReply(200, {"ok": True, "staged": rejected})
        except ValueError as exc:
            return self._jsonReply(400, {"ok": False, "error": str(exc)})

        return self._jsonReply(404, {"ok": False, "error": "Unknown endpoint."})

    def dispatchRequest(
        self,
        method: str,
        raw_target: str,
        headers: Optional[Mapping[str, str]] = None,
        body: bytes = b"",
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Route /api/metacomm/* endpoints and delegate static/Borg routes."""
        verb = str(method or "GET").upper()
        parsed = urllib.parse.urlsplit(str(raw_target or "/"))
        path = parsed.path or "/"
        norm_hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}

        if not path.startswith(self.API_PREFIX) or verb == "OPTIONS":
            return self.borg.dispatch_request(
                verb, raw_target, headers=headers, body=body
            )

        subpath = path[len(self.API_PREFIX) :].strip("/")
        if subpath.startswith("webhook/") and verb == "POST":
            chan = urllib.parse.unquote(subpath[len("webhook/") :]).strip("/")
            return self._handleWebhook(chan, norm_hdrs, body)

        query_dict = urllib.parse.parse_qs(
            parsed.query, keep_blank_values=False
        )
        try:
            principal = self._authenticate(norm_hdrs, query_dict)
        except PermissionError as exc:
            return self._jsonReply(401, {"ok": False, "error": str(exc)})

        if (
            subpath == "threads" or subpath.startswith("threads/")
        ) and verb == "GET":
            return self._handleThreadsGet(subpath, principal, query_dict)

        if subpath in ("stage", "approve", "reject") and verb == "POST":
            return self._handleWritePost(subpath, principal, body)

        return self._jsonReply(404, {"ok": False, "error": "Not found."})

    @classmethod
    def resolvePort(
        cls, environ: Optional[Mapping[str, str]] = None
    ) -> int:
        """Return valid PORT env override in 1..65535 or DEFAULT_PORT 7703."""
        env = os.environ if environ is None else environ
        raw = str(env.get("PORT") or "").strip()
        if raw.isdigit():
            parsed = int(raw)
            if 1 <= parsed <= 65535:
                return parsed
        return cls.DEFAULT_PORT

    def createHttpServer(
        self,
        host: str = "127.0.0.1",
        port: Optional[int] = None,
        bind_and_activate: bool = True,
    ) -> ThreadingHTTPServer:
        """Create a ThreadingHTTPServer bound to Server.dispatchRequest."""
        eff_port = self.resolvePort() if port is None else int(port)
        srv_ref = self

        class _HubHandler(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw_body = self.rfile.read(length) if length > 0 else b""
                status, r_hdrs, chunks = srv_ref.dispatchRequest(
                    self.command,
                    self.path,
                    dict(self.headers.items()),
                    raw_body,
                )
                self.send_response(status)
                for h_k, h_v in r_hdrs.items():
                    self.send_header(h_k, h_v)
                self.end_headers()
                for chunk in chunks:
                    if chunk:
                        self.wfile.write(chunk)

            def do_GET(self) -> None:
                self._serve()

            def do_HEAD(self) -> None:
                self._serve()

            def do_POST(self) -> None:
                self._serve()

            def do_OPTIONS(self) -> None:
                self._serve()

            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

        return ThreadingHTTPServer(
            (host, eff_port), _HubHandler, bind_and_activate=bind_and_activate
        )
