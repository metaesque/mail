"""Canonical multi-channel message envelope with OpenClaw webhook parsing."""

from dataclasses import dataclass, field
import datetime
import hashlib
import json
import re
from typing import Any, Dict, Mapping, Optional, Tuple

from mxy.mail import catalog  # ContactDir


@dataclass(frozen=True)
class MessageEnvelope:
    """Immutable multi-channel message frame for inbound and outbound hops."""

    DIRECTIONS: Tuple[str, ...] = field(
        default=("inbound", "outbound"), init=False, repr=False, compare=False
    )

    envelope_id: str
    project_slug: str
    channel: str
    external_id: str
    direction: str
    sender_handle: str
    recipient_handle: str
    contact_key: str
    thread_key: str
    body: str
    subject: str = ""
    timestamp: str = ""
    quarantined: bool = False
    campaign_profile: str = ""
    attachments: Tuple[Dict[str, Any], ...] = field(default_factory=tuple)
    meta: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate envelope direction, channel, handles, and identifiers."""
        c_dir = catalog.ContactDir
        norm_chan = c_dir.normalizeChannel(self.channel)
        object.__setattr__(self, "channel", norm_chan)
        if self.direction not in ("inbound", "outbound"):
            raise ValueError(f"Invalid envelope direction: {self.direction!r}")
        if not str(self.project_slug or "").strip():
            raise ValueError("project_slug cannot be empty.")
        if not str(self.external_id or "").strip():
            raise ValueError("external_id cannot be empty.")
        if not str(self.contact_key or "").strip():
            raise ValueError("contact_key cannot be empty.")
        if not str(self.body or "").strip() and not self.attachments:
            raise ValueError(
                "Envelope requires non-empty body or attachments."
            )
        norm_sender = c_dir.normalizeHandle(norm_chan, self.sender_handle)
        object.__setattr__(self, "sender_handle", norm_sender)
        if str(self.recipient_handle or "").strip():
            norm_rcpt = c_dir.normalizeHandle(
                norm_chan, self.recipient_handle
            )
            object.__setattr__(self, "recipient_handle", norm_rcpt)
        if not self.timestamp:
            object.__setattr__(self, "timestamp", self.utcNowIso())

    @staticmethod
    def utcNowIso(now_ts: Optional[float] = None) -> str:
        """Format epoch seconds or current UTC time as YYYY-MM-DDTHH:MM:SSZ."""
        dt = (
            datetime.datetime.fromtimestamp(
                float(now_ts), tz=datetime.timezone.utc
            )
            if now_ts is not None
            else datetime.datetime.now(tz=datetime.timezone.utc)
        )
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def buildThreadKey(project_slug: str, contact_key: str) -> str:
        """Build isolated per-recipient thread key scoped to project_slug."""
        proj = str(project_slug or "").strip()
        ckey = str(contact_key or "").strip()
        if not proj or not ckey:
            raise ValueError("Both project_slug and contact_key are required.")
        return f"{proj}:{ckey}"

    @classmethod
    def buildQuarantineKey(cls, channel: str, normalized_handle: str) -> str:
        """Build isolated quarantine contact_key for unrecognized sender."""
        c_dir = catalog.ContactDir
        chan = c_dir.normalizeChannel(channel)
        norm = c_dir.normalizeHandle(chan, normalized_handle)
        slug = re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_") or "unknown"
        digest = hashlib.sha256(f"{chan}:{norm}".encode("utf-8")).hexdigest()[
            :8
        ]
        return f"quarantine__{chan}__{slug}_{digest}"

    def dedupKey(self) -> Tuple[str, str]:
        """Return idempotent (channel, external_id) deduplication tuple."""
        return (self.channel, self.external_id)

    @classmethod
    def _extractWebhookFields(
        cls,
        norm_chan: str,
        payload: Mapping[str, Any],
        now_ts: Optional[float],
    ) -> Dict[str, str]:
        """Extract normalized sender, recipient, text, timestamp, and ext ID."""
        c_dir = catalog.ContactDir
        raw_sender = str(
            payload.get("sender_handle")
            or payload.get("from")
            or payload.get("sender")
            or ""
        ).strip()
        norm_sender = c_dir.normalizeHandle(norm_chan, raw_sender)
        raw_rcpt = str(
            payload.get("recipient_handle")
            or payload.get("to")
            or payload.get("recipient")
            or ""
        ).strip()
        norm_rcpt = (
            c_dir.normalizeHandle(norm_chan, raw_rcpt) if raw_rcpt else ""
        )
        body_txt = str(
            payload.get("body")
            or payload.get("text")
            or payload.get("content")
            or ""
        ).strip()
        subj_txt = str(payload.get("subject") or "").strip()
        ts_str = str(payload.get("timestamp") or "").strip() or cls.utcNowIso(
            now_ts
        )
        raw_ext = str(
            payload.get("external_id")
            or payload.get("message_id")
            or payload.get("id")
            or ""
        ).strip()
        if not raw_ext:
            seed = f"{norm_chan}|{norm_sender}|{ts_str}|{subj_txt}|{body_txt}"
            digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
            raw_ext = f"auto-{digest}"
        return {
            "sender": norm_sender,
            "rcpt": norm_rcpt,
            "body": body_txt,
            "subj": subj_txt,
            "ts": ts_str,
            "ext": raw_ext,
        }

    @classmethod
    def fromWebhook(
        cls,
        project_slug: str,
        channel: str,
        payload: Mapping[str, Any],
        contact_key: str = "",
        quarantined: bool = False,
        now_ts: Optional[float] = None,
    ) -> "MessageEnvelope":
        """Normalize an OpenClaw or relay inbound webhook into an envelope."""
        norm_chan = catalog.ContactDir.normalizeChannel(channel)
        fields = cls._extractWebhookFields(norm_chan, payload, now_ts)
        eff_ckey = str(contact_key or "").strip()
        is_quar = bool(quarantined) or not eff_ckey
        if not eff_ckey:
            eff_ckey = cls.buildQuarantineKey(norm_chan, fields["sender"])

        raw_atts = payload.get("attachments") or ()
        atts = tuple(dict(a) for a in raw_atts if isinstance(a, Mapping))
        raw_meta = payload.get("meta")
        meta_dict = dict(raw_meta) if isinstance(raw_meta, Mapping) else {}
        env_id = hashlib.sha256(
            f"{project_slug}:{norm_chan}:{fields['ext']}".encode("utf-8")
        ).hexdigest()[:16]

        return cls(
            envelope_id=env_id,
            project_slug=project_slug,
            channel=norm_chan,
            external_id=fields["ext"],
            direction="inbound",
            sender_handle=fields["sender"],
            recipient_handle=fields["rcpt"],
            contact_key=eff_ckey,
            thread_key=cls.buildThreadKey(project_slug, eff_ckey),
            subject=fields["subj"],
            body=fields["body"],
            timestamp=fields["ts"],
            quarantined=is_quar,
            campaign_profile=str(payload.get("campaign_profile") or "").strip(),
            attachments=atts,
            meta=meta_dict,
        )

    @classmethod
    def createOutbound(
        cls,
        project_slug: str,
        channel: str,
        sender_handle: str,
        recipient_handle: str,
        contact_key: str,
        body: str,
        subject: str = "",
        external_id: str = "",
        campaign_profile: str = "",
        meta: Optional[Mapping[str, Any]] = None,
        now_ts: Optional[float] = None,
    ) -> "MessageEnvelope":
        """Construct a validated outbound envelope for a verified contact."""
        norm_chan = catalog.ContactDir.normalizeChannel(channel)
        ts_str = cls.utcNowIso(now_ts)
        ext = str(external_id or "").strip()
        if not ext:
            seed = (
                f"out|{project_slug}|{contact_key}|{norm_chan}|{ts_str}|{body}"
            )
            ext = "out-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
        env_id = hashlib.sha256(
            f"{project_slug}:{norm_chan}:{ext}".encode("utf-8")
        ).hexdigest()[:16]
        return cls(
            envelope_id=env_id,
            project_slug=project_slug,
            channel=norm_chan,
            external_id=ext,
            direction="outbound",
            sender_handle=sender_handle,
            recipient_handle=recipient_handle,
            contact_key=contact_key,
            thread_key=cls.buildThreadKey(project_slug, contact_key),
            subject=str(subject or "").strip(),
            body=str(body or "").strip(),
            timestamp=ts_str,
            quarantined=False,
            campaign_profile=str(campaign_profile or "").strip(),
            attachments=(),
            meta=dict(meta) if isinstance(meta, Mapping) else {},
        )

    def toDict(self) -> Dict[str, Any]:
        """Serialize envelope into a JSON-compatible dictionary."""
        return {
            "envelope_id": self.envelope_id,
            "project_slug": self.project_slug,
            "channel": self.channel,
            "external_id": self.external_id,
            "direction": self.direction,
            "sender_handle": self.sender_handle,
            "recipient_handle": self.recipient_handle,
            "contact_key": self.contact_key,
            "thread_key": self.thread_key,
            "subject": self.subject,
            "body": self.body,
            "timestamp": self.timestamp,
            "quarantined": self.quarantined,
            "campaign_profile": self.campaign_profile,
            "attachments": [dict(a) for a in self.attachments],
            "meta": dict(self.meta),
        }

    def toJsonlLine(self) -> str:
        """Serialize envelope as a compact single-line JSON record."""
        return json.dumps(
            self.toDict(), ensure_ascii=False, separators=(",", ":")
        )

    @classmethod
    def fromDict(cls, raw: Mapping[str, Any]) -> "MessageEnvelope":
        """Hydrate MessageEnvelope from a parsed dictionary."""
        atts = tuple(
            dict(a)
            for a in (raw.get("attachments") or ())
            if isinstance(a, Mapping)
        )
        meta_raw = raw.get("meta")
        return cls(
            envelope_id=str(raw["envelope_id"]),
            project_slug=str(raw["project_slug"]),
            channel=str(raw["channel"]),
            external_id=str(raw["external_id"]),
            direction=str(raw["direction"]),
            sender_handle=str(raw["sender_handle"]),
            recipient_handle=str(raw.get("recipient_handle") or ""),
            contact_key=str(raw["contact_key"]),
            thread_key=str(raw["thread_key"]),
            subject=str(raw.get("subject") or ""),
            body=str(raw.get("body") or ""),
            timestamp=str(raw.get("timestamp") or ""),
            quarantined=bool(raw.get("quarantined", False)),
            campaign_profile=str(raw.get("campaign_profile") or ""),
            attachments=atts,
            meta=dict(meta_raw) if isinstance(meta_raw, Mapping) else {},
        )

    @classmethod
    def fromJsonlLine(cls, line: str) -> "MessageEnvelope":
        """Parse a single JSONL line into a MessageEnvelope."""
        parsed = json.loads(line.strip())
        if not isinstance(parsed, Mapping):
            raise ValueError("Envelope JSONL line must decode to an object.")
        return cls.fromDict(parsed)

    # Backward-compatible snake_case aliases for CLI and switchboard callers.
    utc_now_iso = utcNowIso
    build_thread_key = buildThreadKey
    build_quarantine_key = buildQuarantineKey
    dedup_key = dedupKey
    from_openclaw_webhook = fromWebhook
    create_outbound = createOutbound
    to_dict = toDict
    to_jsonl_line = toJsonlLine
    from_dict = fromDict
    from_jsonl_line = fromJsonlLine
