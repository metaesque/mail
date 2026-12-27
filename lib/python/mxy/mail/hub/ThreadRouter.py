"""Idempotent multi-channel thread router and human-gated outbound stager."""

import datetime
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import catalog  # ContactDir, ProfileCatalog
from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # TranscriptCompiler

from .MessageEnvelope import MessageEnvelope


class ThreadRouter:
    """Routes inbound webhooks to isolated threads and gates outbound replies."""

    LEDGER_REL_PATH = "metacomm/messages_ledger.jsonl"
    STAGING_REL_PATH = "metacomm/outbound_staging.json"
    DEFAULT_SELF_HANDLES: Dict[str, str] = {
        "sms": "+10000000000",
        "whatsapp": "+10000000000",
        "signal": "+10000000000",
        "telegram": "@metacomm_hub",
        "discord": "metacomm.hub",
    }

    def __init__(
        self,
        paths: core.Paths,
        config: Optional[core.ProjectConfig] = None,
        directory: Optional[catalog.ContactDir] = None,
        profiles: Optional[catalog.ProfileCatalog] = None,
        outbound_sender: Optional[
            Callable[[MessageEnvelope, Dict[str, Any]], Optional[str]]
        ] = None,
        clock_fn: Callable[[], float] = time.time,
    ) -> None:
        """Bind workspace paths, contact directory, profiles, and IO seams."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self.directory = directory or catalog.ContactDir(
            paths, config=self.config
        )
        self.profiles = profiles or catalog.ProfileCatalog(
            paths, config=self.config
        )
        self._outbound_sender = outbound_sender
        self._clock_fn = clock_fn

    @property
    def ledgerPath(self) -> Path:
        """Return append-only project/data/mail/metacomm/messages_ledger.jsonl."""
        return self.paths.domain_rfq_dir / self.LEDGER_REL_PATH

    @property
    def stagingPath(self) -> Path:
        """Return project/data/mail/metacomm/outbound_staging.json path."""
        return self.paths.domain_rfq_dir / self.STAGING_REL_PATH

    def loadEnvelopes(self) -> List[MessageEnvelope]:
        """Load chronological envelopes from JSONL ledger, deduplicating."""
        p = self.ledgerPath
        if not p.is_file():
            return []
        seen: Dict[Tuple[str, str], MessageEnvelope] = {}
        ordered: List[MessageEnvelope] = []
        for raw_line in p.read_text(encoding="utf-8").splitlines():
            clean = raw_line.strip()
            if not clean:
                continue
            env = MessageEnvelope.fromJsonlLine(clean)
            dkey = env.dedupKey()
            if dkey not in seen:
                seen[dkey] = env
                ordered.append(env)
        return ordered

    @staticmethod
    def _isoToEpoch(raw_ts: Any) -> float:
        """Convert ISO-8601 string or numeric timestamp into epoch seconds."""
        if isinstance(raw_ts, (int, float)):
            return float(raw_ts)
        txt = str(raw_ts or "").strip()
        if not txt:
            return 0.0
        try:
            return float(txt)
        except ValueError:
            pass
        norm = txt[ : -1] + "+00:00" if txt.endswith("Z") else txt
        try:
            dt = datetime.datetime.fromisoformat(norm)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.timestamp()
        except ValueError:
            return 0.0

    def envelopesForContact(
        self, contact_key: str, include_quarantined: bool = False
    ) -> List[Dict[str, Any]]:
        """Return chronological METACOMM_MSG dicts for contact_key."""
        clean_key = str(contact_key or "").strip()
        if not clean_key:
            return []
        proj_low = self.config.project_slug.lower()
        out: List[Dict[str, Any]] = []
        for env in self.loadEnvelopes():
            if env.quarantined and not include_quarantined:
                continue
            if env.contact_key != clean_key:
                continue
            e_proj = str(env.project_slug or "").strip().lower()
            if e_proj and e_proj != proj_low:
                continue
            item = env.toDict()
            raw_ts = item.get("timestamp")
            if isinstance(raw_ts, str) and raw_ts.strip():
                item.setdefault("created_at", raw_ts)
                item.setdefault("date", raw_ts)
            item["timestamp"] = self._isoToEpoch(raw_ts)
            item["channel_kind"] = "METACOMM_MSG"
            out.append(item)
        return out

    def refreshTranscript(
        self,
        contact_key: str,
        record: Optional[Mapping[str, Any]] = None,
        emails: Sequence[Mapping[str, Any]] = (),
        call_logs: Sequence[Mapping[str, Any]] = (),
    ) -> Optional[Dict[str, Any]]:
        """Compile transcript.md for contact_key including METACOMM_MSG nodes."""
        clean_key = str(contact_key or "").strip()
        if not clean_key or clean_key.startswith("quarantine__"):
            return None
        mc_msgs = self.envelopesForContact(clean_key)
        v_dir = self.paths.vendorThreadsDir / clean_key
        logs = (
            list(call_logs)
            if call_logs
            else core.StateStore.loadVendorLogs(v_dir)
        )
        if not emails and not logs and not mc_msgs:
            return None
        if record is not None:
            rec_dict = dict(record)
        else:
            c_info = self.directory.buildDir().get(clean_key) or {}
            prim = str(c_info.get("primary_category") or "advisor")
            rec_dict = {
                "key": clean_key,
                "vendor_name": str(c_info.get("name") or clean_key),
                "primary_category": prim,
                "roles": list(c_info.get("roles") or [prim]),
                "opsec_tier": c_info.get("opsec_tier"),
                "mode": "outreach",
            }
        now_iso = MessageEnvelope.utcNowIso(float(self._clock_fn()))
        compiler = message.TranscriptCompiler(self.paths, config=self.config)
        return compiler.writeTranscript(
            rec_dict,
            emails=emails,
            call_logs=logs,
            metacomm_msgs=mc_msgs,
            last_synced_at=now_iso,
            vendor_dir=v_dir,
        )

    def _appendIfNew(
        self, env: MessageEnvelope
    ) -> Tuple[bool, MessageEnvelope]:
        """Append envelope to JSONL ledger when dedupKey is not yet present."""
        existing_by_key = {e.dedupKey(): e for e in self.loadEnvelopes()}
        prior = existing_by_key.get(env.dedupKey())
        if prior is not None:
            return False, prior
        self.ledgerPath.parent.mkdir(parents=True, exist_ok=True)
        with self.ledgerPath.open("a", encoding="utf-8") as fh:
            fh.write(env.toJsonlLine() + "\n")
        return True, env

    def _resolveSelfHandle(self, channel: str) -> str:
        """Return normalized operator sender handle for target channel."""
        if channel == "email":
            return catalog.ContactDir.normalizeHandle(
                "email", self.config.gmail_user or "wade@hq.example.com"
            )
        return self.DEFAULT_SELF_HANDLES[channel]

    def ingestInbound(
        self,
        channel: str,
        payload: Mapping[str, Any],
        directory_snapshot: Optional[Mapping[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Ingest an inbound webhook payload idempotently into its thread."""
        norm_chan = catalog.ContactDir.normalizeChannel(channel)
        raw_sender = str(
            payload.get("sender_handle")
            or payload.get("from")
            or payload.get("sender")
            or ""
        ).strip()
        active_dir = (
            directory_snapshot
            if directory_snapshot is not None
            else self.directory.buildDir()
        )
        matched = self.directory.resolveByHandle(
            norm_chan, raw_sender, directory=active_dir
        )
        ckey = str(matched["key"]) if matched is not None else ""
        prof = (
            str(matched.get("campaign_profile") or "")
            if matched is not None
            else ""
        )
        enriched = dict(payload)
        if prof and not enriched.get("campaign_profile"):
            enriched["campaign_profile"] = prof

        candidate = MessageEnvelope.fromWebhook(
            project_slug=self.config.project_slug,
            channel=norm_chan,
            payload=enriched,
            contact_key=ckey,
            quarantined=(matched is None),
            now_ts=float(self._clock_fn()),
        )
        inserted, stored = self._appendIfNew(candidate)
        if not inserted:
            status = "duplicate"
        elif stored.quarantined:
            status = "quarantined"
        else:
            status = "routed"
        return {
            "status": status,
            "duplicate": not inserted,
            "thread_key": stored.thread_key,
            "contact_key": stored.contact_key,
            "quarantined": stored.quarantined,
            "envelope": stored.toDict(),
        }

    def loadStaged(self) -> Dict[str, Dict[str, Any]]:
        """Load staged outbound reply records keyed by stage_id."""
        p = self.stagingPath
        if not p.is_file():
            return {}
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw.get("staged", raw) if isinstance(raw, Mapping) else {}
        if not isinstance(items, Mapping):
            return {}
        return {
            str(k): dict(v)
            for k, v in items.items()
            if isinstance(v, Mapping) and str(k).strip()
        }

    def _saveStaged(self, staged_dict: Mapping[str, Dict[str, Any]]) -> None:
        """Persist staged outbound dictionary atomically."""
        afw_obj = getattr(workspace, "AtomicFileWriter")
        writer = getattr(afw_obj, "AtomicFileWriter", afw_obj)
        writer.write_json_atomic(
            self.stagingPath, {"staged": dict(staged_dict)}
        )

    @staticmethod
    def _buildThreadEntry(
        t_key: str,
        msgs: List[MessageEnvelope],
        dir_dict: Mapping[str, Dict[str, Any]],
        staged_dict: Mapping[str, Dict[str, Any]],
    ) -> Tuple[bool, Dict[str, Any]]:
        """Compile summary dictionary and quarantine flag for one thread."""
        ckey = msgs[0].contact_key if msgs else t_key.split(":", 1)[-1]
        c_info = dir_dict.get(ckey) or {}
        is_quar = (
            bool(msgs[0].quarantined)
            if msgs
            else ckey.startswith("quarantine__")
        )
        pending = [
            dict(it)
            for it in staged_dict.values()
            if it.get("thread_key") == t_key
            and it.get("status") == "PENDING_APPROVAL"
        ]
        channels_used = list(dict.fromkeys(m.channel for m in msgs))
        entry = {
            "thread_key": t_key,
            "contact_key": ckey,
            "contact_name": str(c_info.get("name") or ckey),
            "preferred_channel": str(c_info.get("preferred_channel") or ""),
            "opsec_tier": int(c_info.get("opsec_tier", 1)),
            "quarantined": is_quar,
            "channels_active": channels_used,
            "message_count": len(msgs),
            "pending_outbound_count": len(pending),
            "latest_timestamp": msgs[-1].timestamp if msgs else "",
            "messages": [m.toDict() for m in msgs],
            "pending_outbound": pending,
        }
        return is_quar, entry

    def listThreads(
        self, include_quarantined: bool = False
    ) -> List[Dict[str, Any]]:
        """Aggregate chronological per-recipient threads and staging state."""
        envelopes = self.loadEnvelopes()
        dir_dict = self.directory.buildDir()
        staged_dict = self.loadStaged()

        grouped: Dict[str, List[MessageEnvelope]] = {}
        for env in envelopes:
            if env.quarantined and not include_quarantined:
                continue
            grouped.setdefault(env.thread_key, []).append(env)

        for st_item in staged_dict.values():
            t_key = str(st_item.get("thread_key") or "")
            if t_key and t_key not in grouped:
                grouped[t_key] = []

        summaries: List[Dict[str, Any]] = []
        for t_key, msgs in sorted(grouped.items()):
            is_quar, entry = self._buildThreadEntry(
                t_key, msgs, dir_dict, staged_dict
            )
            if is_quar and not include_quarantined:
                continue
            summaries.append(entry)
        return summaries

    def getThread(self, contact_or_thread_key: str) -> Dict[str, Any]:
        """Return isolated thread view for contact or thread key."""
        token = str(contact_or_thread_key or "").strip()
        target_tkey = (
            token
            if ":" in token
            else MessageEnvelope.buildThreadKey(
                self.config.project_slug, token
            )
        )
        for item in self.listThreads(include_quarantined=True):
            if item["thread_key"] == target_tkey:
                return item
        raise KeyError(f"Thread not found for {contact_or_thread_key!r}.")

    @staticmethod
    def _allocateStageId(
        seed: str, staged_dict: Mapping[str, Dict[str, Any]]
    ) -> str:
        """Compute unique deterministic stage_id for an outbound candidate."""
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
        base_id = f"stg_{digest}"
        stage_id = base_id
        seq = 1
        while stage_id in staged_dict:
            seq += 1
            stage_id = f"{base_id}_{seq}"
        return stage_id

    def stageOutbound(
        self,
        contact_key: str,
        body: str,
        subject: str = "",
        channel: Optional[str] = None,
        profile_id: Optional[str] = None,
        sender_handle: str = "",
    ) -> Dict[str, Any]:
        """Validate OPSEC and stage a human-gated PENDING_APPROVAL reply."""
        clean_ckey = str(contact_key or "").strip()
        if clean_ckey.startswith("quarantine__"):
            raise ValueError(
                "Cannot stage outbound reply to quarantined thread "
                f"{clean_ckey!r}."
            )
        dir_dict = self.directory.buildDir()
        target_chan, target_handle, contact_entry = (
            self.directory.resolveTarget(
                clean_ckey, requested_channel=channel, directory=dir_dict
            )
        )
        eff_profile = str(
            profile_id
            or contact_entry.get("campaign_profile")
            or "investor_outreach"
        ).strip()
        validated = self.profiles.validateOutbound(
            eff_profile, contact_entry, subject=subject, body=body
        )

        now_iso = MessageEnvelope.utcNowIso(float(self._clock_fn()))
        eff_sender = (
            catalog.ContactDir.normalizeHandle(target_chan, sender_handle)
            if str(sender_handle or "").strip()
            else self._resolveSelfHandle(target_chan)
        )
        staged_dict = self.loadStaged()
        seed = (
            f"{self.config.project_slug}|{clean_ckey}|{target_chan}|"
            f"{now_iso}|{validated['body']}"
        )
        stage_id = self._allocateStageId(seed, staged_dict)
        record = {
            "stage_id": stage_id,
            "project_slug": self.config.project_slug,
            "contact_key": clean_ckey,
            "thread_key": MessageEnvelope.buildThreadKey(
                self.config.project_slug, clean_ckey
            ),
            "channel": target_chan,
            "sender_handle": eff_sender,
            "recipient_handle": target_handle,
            "profile_id": validated["profile_id"],
            "opsec_tier": validated["opsec_tier"],
            "subject": validated["subject"],
            "body": validated["body"],
            "status": "PENDING_APPROVAL",
            "created_at": now_iso,
            "approved_by": "",
            "approved_at": "",
            "sent_external_id": "",
        }
        staged_dict[stage_id] = record
        self._saveStaged(staged_dict)
        return dict(record)

    def _buildApprovedEnv(
        self,
        item: Mapping[str, Any],
        contact_entry: Dict[str, Any],
        clean_id: str,
        actor: str,
        now_val: float,
        send_fn: Optional[
            Callable[[MessageEnvelope, Dict[str, Any]], Optional[str]]
        ],
    ) -> MessageEnvelope:
        """Dispatch approved outbound envelope via sender seam and finalize ID."""
        ckey = str(item["contact_key"])
        meta = {"stage_id": clean_id, "approved_by": actor}
        provisional = MessageEnvelope.createOutbound(
            project_slug=self.config.project_slug,
            channel=item["channel"],
            sender_handle=item["sender_handle"],
            recipient_handle=item["recipient_handle"],
            contact_key=ckey,
            body=item["body"],
            subject=item["subject"],
            external_id=f"out-{clean_id}",
            campaign_profile=item["profile_id"],
            meta=meta,
            now_ts=now_val,
        )
        active_sender = send_fn or self._outbound_sender
        provider_ext = (
            active_sender(provisional, contact_entry)
            if active_sender is not None
            else None
        )
        if provider_ext and str(provider_ext).strip():
            return MessageEnvelope.createOutbound(
                project_slug=self.config.project_slug,
                channel=item["channel"],
                sender_handle=item["sender_handle"],
                recipient_handle=item["recipient_handle"],
                contact_key=ckey,
                body=item["body"],
                subject=item["subject"],
                external_id=str(provider_ext).strip(),
                campaign_profile=item["profile_id"],
                meta=meta,
                now_ts=now_val,
            )
        return provisional

    def _verifyApprovalTarget(
        self, item: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Re-verify recipient handle membership and OPSEC policy pre-send."""
        dir_dict = self.directory.buildDir()
        ckey = str(item["contact_key"])
        if ckey not in dir_dict:
            raise ValueError(
                f"Contact {ckey!r} no longer exists in directory."
            )
        contact_entry = dir_dict[ckey]
        allowed_handles = contact_entry["handles"].get(item["channel"]) or []
        if item["recipient_handle"] not in allowed_handles:
            raise ValueError(
                f"Recipient handle {item['recipient_handle']!r} is not "
                f"verified on {ckey!r}."
            )
        self.profiles.validateOutbound(
            item["profile_id"],
            contact_entry,
            subject=item["subject"],
            body=item["body"],
        )
        return contact_entry

    def approveOutbound(
        self,
        stage_id: str,
        approved_by: str = "operator",
        send_fn: Optional[
            Callable[[MessageEnvelope, Dict[str, Any]], Optional[str]]
        ] = None,
    ) -> Dict[str, Any]:
        """Approve a staged outbound reply, re-verify OPSEC, send, and log."""
        actor = str(approved_by or "").strip()
        if not actor:
            raise ValueError("approved_by actor cannot be empty.")
        staged_dict = self.loadStaged()
        clean_id = str(stage_id or "").strip()
        if clean_id not in staged_dict:
            raise ValueError(f"Unknown outbound stage_id: {clean_id!r}")

        item = dict(staged_dict[clean_id])
        if item["status"] == "SENT":
            return {"status": "already_sent", "staged": item, "envelope": None}
        if item["status"] != "PENDING_APPROVAL":
            raise ValueError(
                f"Staged item {clean_id!r} cannot be approved from "
                f"status {item['status']!r}."
            )

        contact_entry = self._verifyApprovalTarget(item)
        now_val = float(self._clock_fn())
        final_env = self._buildApprovedEnv(
            item, contact_entry, clean_id, actor, now_val, send_fn
        )
        self._appendIfNew(final_env)

        item["status"] = "SENT"
        item["approved_by"] = actor
        item["approved_at"] = MessageEnvelope.utcNowIso(now_val)
        item["sent_external_id"] = final_env.external_id
        staged_dict[clean_id] = item
        self._saveStaged(staged_dict)
        return {
            "status": "sent",
            "staged": item,
            "envelope": final_env.toDict(),
        }

    def rejectOutbound(
        self, stage_id: str, reason: str = ""
    ) -> Dict[str, Any]:
        """Mark a staged outbound draft REJECTED without sending or logging."""
        staged_dict = self.loadStaged()
        clean_id = str(stage_id or "").strip()
        if clean_id not in staged_dict:
            raise ValueError(f"Unknown outbound stage_id: {clean_id!r}")
        item = dict(staged_dict[clean_id])
        if item["status"] != "PENDING_APPROVAL":
            raise ValueError(
                f"Cannot reject stage_id {clean_id!r} in "
                f"status {item['status']!r}."
            )
        item["status"] = "REJECTED"
        item["reject_reason"] = str(reason or "").strip()
        staged_dict[clean_id] = item
        self._saveStaged(staged_dict)
        return item

    ledger_path = ledgerPath
    staging_path = stagingPath
    load_envelopes = loadEnvelopes
    _append_envelope_if_new = _appendIfNew
    _resolve_self_handle = _resolveSelfHandle
    ingest_inbound = ingestInbound
    load_staged_outbound = loadStaged
    _save_staged_outbound = _saveStaged
    list_threads = listThreads
    get_thread = getThread
    stage_outbound = stageOutbound
    approve_outbound = approveOutbound
    reject_outbound = rejectOutbound
    envelopes_for_contact = envelopesForContact
    refresh_transcript = refreshTranscript
