"""Google Workspace Chat threaded space adapter with Cards v2 and HTTP seam."""

import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple
import urllib.parse

from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import core  # Paths, ProjectConfig

from .Adapter import Adapter
from .MessageEnvelope import MessageEnvelope

HttpTransportFn = Callable[
    [str, Dict[str, Any], Dict[str, str]], Tuple[int, Dict[str, Any]]
]


def _commonCls(pkg: Any, name: str) -> Any:
    """Resolve a mxy.core subpackage export whether module or class."""
    obj = getattr(pkg, name)
    return getattr(obj, name, obj)


class ChatAdapter(Adapter):
    """Publishes per-recipient MetaComm threads into Google Chat spaces."""

    ADAPTER_KIND = "google_chat_workspace"
    REPLY_OPTION = "REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD"
    THREADS_REL_PATH = "metacomm/gchat_threads.json"
    CHAT_API_BASE = "https://chat.googleapis.com/v1"
    ENV_ACCOUNT_EMAIL_KEYS = (
        "WMC_GCHAT_ACCOUNT_EMAIL",
        "WMC_RFQ_ACCOUNT_EMAIL",
    )

    @classmethod
    def resolveAccountEmail(
        cls,
        paths: Optional[core.Paths] = None,
        account_email: str = "",
        config: Optional[core.ProjectConfig] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> str:
        """Resolve Workspace account email from arg, config, file, or env."""
        explicit = str(account_email or "").strip()
        if explicit:
            return explicit

        if config is not None:
            cfg_email = str(getattr(config, "gmail_user", "") or "").strip()
            if cfg_email:
                return cfg_email

        if paths is not None:
            cfg_attr = getattr(paths, "configPath", None)
            if cfg_attr is not None:
                cfg_path = Path(cfg_attr() if callable(cfg_attr) else cfg_attr)
                if cfg_path.is_file():
                    try:
                        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        raw = {}
                    if isinstance(raw, Mapping):
                        disk_email = str(raw.get("gmail_user") or "").strip()
                        if disk_email:
                            return disk_email

        env_map: Mapping[str, str] = os.environ if environ is None else environ
        for env_key in cls.ENV_ACCOUNT_EMAIL_KEYS:
            env_val = str(env_map.get(env_key, "") or "").strip()
            if env_val:
                return env_val

        return ""

    def __init__(
        self,
        paths: core.Paths,
        account_email: str = "",
        webhook_url: str = "",
        space_name: str = "",
        bearer_token: str = "",
        http_transport: Optional[HttpTransportFn] = None,
        config: Optional[core.ProjectConfig] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Bind Workspace account, space or webhook endpoint, and HTTP seam."""
        resolved_email = self.resolveAccountEmail(
            paths=paths,
            account_email=account_email,
            config=config,
            environ=environ,
        )
        super().__init__(account_email=resolved_email)
        self.assertSupported(resolved_email)
        self.paths = paths
        self.webhook_url = str(webhook_url or "").strip()
        self.space_name = str(space_name or "").strip().strip("/")
        self.bearer_token = str(bearer_token or "").strip()
        self._http_transport: HttpTransportFn = http_transport or (
            lambda url, body, hdrs: self.postJson(url, body, hdrs)
        )

    @property
    def threadsPath(self) -> Path:
        """Return path to persisted Google Chat per-recipient bindings."""
        return self.paths.domain_rfq_dir / self.THREADS_REL_PATH

    def supportsAccount(self, account_email: Optional[str] = None) -> bool:
        """Return True strictly for non-consumer Google Workspace accounts."""
        target = (
            self.account_email
            if account_email is None
            else str(account_email)
        )
        return self.isWorkspaceAccount(target)

    def loadBindings(self) -> Dict[str, Dict[str, Any]]:
        """Load persisted thread_key to Google Chat thread metadata mapping."""
        p = self.threadsPath
        if not p.is_file():
            return {}
        loaded = json.loads(p.read_text(encoding="utf-8"))
        threads = (
            loaded.get("threads", loaded) if isinstance(loaded, Mapping) else {}
        )
        if not isinstance(threads, Mapping):
            return {}
        return {
            str(k): dict(v)
            for k, v in threads.items()
            if isinstance(v, Mapping) and str(k).strip()
        }

    def resolveThreadKey(self, envelope: MessageEnvelope) -> str:
        """Resolve deterministic Google Chat threadKey for envelope."""
        bindings = self.loadBindings()
        saved = bindings.get(envelope.thread_key) or {}
        if saved.get("gchat_thread_key"):
            return str(saved["gchat_thread_key"])
        return f"metacomm-{envelope.project_slug}-{envelope.contact_key}"

    def buildTargetUrl(self) -> Tuple[str, Dict[str, str]]:
        """Construct Google Chat webhook or REST API URL and headers."""
        headers: Dict[str, str] = {
            "Content-Type": "application/json; charset=utf-8"
        }
        if self.webhook_url:
            parts = urllib.parse.urlsplit(self.webhook_url)
            q_items = dict(
                urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
            )
            q_items["messageReplyOption"] = self.REPLY_OPTION
            new_query = urllib.parse.urlencode(q_items)
            target = urllib.parse.urlunsplit(
                (
                    parts.scheme,
                    parts.netloc,
                    parts.path,
                    new_query,
                    parts.fragment,
                )
            )
            return target, headers

        if self.space_name:
            space_path = (
                self.space_name
                if self.space_name.startswith("spaces/")
                else f"spaces/{self.space_name}"
            )
            query = urllib.parse.urlencode(
                {"messageReplyOption": self.REPLY_OPTION}
            )
            target = f"{self.CHAT_API_BASE}/{space_path}/messages?{query}"
            if self.bearer_token:
                headers["Authorization"] = f"Bearer {self.bearer_token}"
            return target, headers

        raise ValueError(
            "ChatAdapter requires either webhook_url or space_name."
        )

    def buildCardPayload(
        self,
        envelope: MessageEnvelope,
        contact: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Format a Google Chat Cards v2 threaded message payload."""
        c_info = dict(contact or {})
        c_name = str(c_info.get("name") or envelope.contact_key)
        tier = int(c_info.get("opsec_tier", 1))
        dir_badge = (
            "INBOUND" if envelope.direction == "inbound" else "OUTBOUND"
        )
        g_tkey = self.resolveThreadKey(envelope)
        saved = self.loadBindings().get(envelope.thread_key) or {}

        thread_obj: Dict[str, str] = {"threadKey": g_tkey}
        if saved.get("thread_name"):
            thread_obj["name"] = str(saved["thread_name"])

        chan_txt = f"{envelope.channel.upper()} | {envelope.sender_handle}"
        widgets = [
            {
                "decoratedText": {
                    "topLabel": "Channel & Handle",
                    "text": chan_txt,
                }
            },
            {
                "decoratedText": {
                    "topLabel": "OPSEC Tier & Thread",
                    "text": f"T{tier} | {envelope.thread_key}",
                }
            },
        ]
        if envelope.subject:
            widgets.append(
                {
                    "decoratedText": {
                        "topLabel": "Subject",
                        "text": envelope.subject,
                    }
                }
            )
        widgets.append({"textParagraph": {"text": envelope.body}})
        sub_txt = f"{envelope.project_slug} | {envelope.channel}"
        return {
            "text": (
                f"[{dir_badge} {envelope.channel.upper()}] "
                f"{c_name}: {envelope.body}"
            ),
            "thread": thread_obj,
            "cardsV2": [
                {
                    "cardId": f"mc-{envelope.envelope_id}",
                    "card": {
                        "header": {
                            "title": f"{c_name} ({dir_badge})",
                            "subtitle": sub_txt,
                        },
                        "sections": [{"widgets": widgets}],
                    },
                }
            ],
        }

    def publishEnvelope(
        self,
        envelope: MessageEnvelope,
        contact: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Dispatch envelope to Google Chat and persist thread binding."""
        self.assertSupported()
        url, headers = self.buildTargetUrl()
        payload = self.buildCardPayload(envelope, contact=contact)
        g_tkey = str(payload["thread"]["threadKey"])

        status_code, resp = self._http_transport(url, payload, headers)
        if status_code < 200 or status_code >= 300:
            raise RuntimeError(
                f"Google Workspace Chat HTTP {status_code} failure: {resp}"
            )

        resp_thread = resp.get("thread") if isinstance(resp, Mapping) else None
        thread_name = (
            str(resp_thread.get("name") or "")
            if isinstance(resp_thread, Mapping)
            else ""
        )
        msg_name = (
            str(resp.get("name") or "") if isinstance(resp, Mapping) else ""
        )

        bindings = self.loadBindings()
        prior = dict(bindings.get(envelope.thread_key) or {})
        prior["gchat_thread_key"] = g_tkey
        if thread_name:
            prior["thread_name"] = thread_name
        prior["last_envelope_id"] = envelope.envelope_id
        prior["updated_at"] = envelope.timestamp
        bindings[envelope.thread_key] = prior

        writer = _commonCls(workspace, "AtomicFileWriter")
        writer.write_json_atomic(self.threadsPath, {"threads": bindings})

        return {
            "ok": True,
            "adapter": self.ADAPTER_KIND,
            "status_code": status_code,
            "thread_key": envelope.thread_key,
            "gchat_thread_key": g_tkey,
            "thread_name": prior.get("thread_name", ""),
            "message_name": msg_name,
        }
