"""Two-mode RFQ counterparty merger and general-inbox episode partitioner."""

"""Two-mode RFQ counterparty merger and general-inbox episode partitioner."""

import email.utils
import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .SidecarWriter import SidecarWriter


class EpisodePartitioner:
    """Merges Mode-1 RFQ channels and splits Mode-2 inbox References graphs."""

    EPOCH_MAX_BYTES: int = 184320
    DEFAULT_DORMANCY_DAYS: float = 30.0
    SECONDS_PER_DAY: float = 86400.0
    SIDECAR_LINK_OVERHEAD: int = 360
    NODE_HEADER_OVERHEAD: int = 420

    _SUBJ_PREFIX_RE = re.compile(
        r"^(?:\s*(?:re|fwd?|aw|wg)\s*(?:\[\d+\])?\s*:\s*"
        r"|\s*\[(?:external|ext|spam|bulk)\]\s*)+",
        re.IGNORECASE,
    )
    _MSG_ID_RE = re.compile(r"<[^<>\s]+>")
    _CAL_PREFIXES: Tuple[str, ...] = (
        "invitation:",
        "updated invitation:",
        "canceled event:",
        "cancelled event:",
    )
    _OTP_PHRASES: Tuple[str, ...] = (
        "verification code",
        "security code",
        "one-time passcode",
        "one-time password",
        "2fa code",
        "authentication code",
        "login code",
        "sign-in code",
    )
    _RECEIPT_PHRASES: Tuple[str, ...] = (
        "your receipt",
        "payment receipt",
        "order confirmation",
        "payment confirmation",
        "subscription receipt",
        "invoice receipt",
    )
    _AUTO_ACK_PHRASES: Tuple[str, ...] = (
        "do not reply to this",
        "this is an automated message",
        "automatic acknowledgment",
        "auto-acknowledgment",
        "we received your request",
    )
    _NOREPLY_TOKENS: Tuple[str, ...] = (
        "noreply",
        "no-reply",
        "donotreply",
        "do-not-reply",
        "mailer-daemon",
    )
    _RECEIPT_SENDERS: Tuple[str, ...] = (
        "noreply",
        "no-reply",
        "donotreply",
        "do-not-reply",
        "receipts@",
        "billing@",
        "orders@",
        "payments@",
    )
    _KIND_RANK: Dict[str, int] = {
        "EMAIL": 1,
        "CALL_LOG": 2,
        "METACOMM_MSG": 3,
        "AUDIOX_MEETING": 4,
    }

    def __init__(
        self,
        epoch_max_bytes: int = EPOCH_MAX_BYTES,
        dormancy_days: float = DEFAULT_DORMANCY_DAYS,
    ) -> None:
        """Configure byte rotation threshold and Mode-2 dormancy window."""
        self.epoch_max_bytes = max(int(epoch_max_bytes), 4096)
        self.dormancy_days = max(float(dormancy_days), 1.0)

    @classmethod
    def normalizeSubject(cls, raw_subject: str) -> str:
        """Strip reply/forward prefixes and normalize subject whitespace."""
        cleaned = cls._SUBJ_PREFIX_RE.sub("", str(raw_subject or "").strip())
        collapsed = re.sub(r"\s+", " ", cleaned).strip().lower()
        return collapsed

    @staticmethod
    def extractHandles(item: Mapping[str, Any]) -> Set[str]:
        """Extract normalized lowercase email or channel participant handles."""
        handles: Set[str] = set()
        addr_fields = (
            item.get("from", ""),
            item.get("to", ""),
            item.get("cc", ""),
        )
        for _, addr in email.utils.getaddresses(
            [str(v) for v in addr_fields if v]
        ):
            clean = addr.strip().lower()
            if clean and "@" in clean:
                handles.add(clean)
        for key in ("sender_handle", "recipient_handle"):
            raw_h = str(item.get(key) or "").strip().lower()
            if raw_h:
                handles.add(raw_h)
        raw_parts = item.get("participants")
        if isinstance(raw_parts, (list, tuple, set)):
            for part in raw_parts:
                clean_p = str(part or "").strip().lower()
                if clean_p:
                    handles.add(clean_p)
        return handles

    @classmethod
    def parseRefs(cls, raw_val: Any) -> List[str]:
        """Parse deduplicated RFC 822 Message-ID tokens from header values."""
        if isinstance(raw_val, (list, tuple)):
            text = " ".join(str(x) for x in raw_val if x)
        else:
            text = str(raw_val or "")
        if not text.strip():
            return []
        bracketed = cls._MSG_ID_RE.findall(text)
        tokens = bracketed if bracketed else text.split()
        out: List[str] = []
        for tok in tokens:
            clean = tok.strip()
            if clean and clean not in out:
                out.append(clean)
        return out

    @classmethod
    def estimateBytes(
        cls,
        node: Mapping[str, Any],
        inline_max: int = SidecarWriter.INLINE_MAX_BYTES,
    ) -> int:
        """Estimate compiled UTF-8 byte footprint for a single node."""
        body = str(
            node.get("delta_body")
            or node.get("body")
            or node.get("text")
            or node.get("full_body")
            or ""
        )
        total = cls.NODE_HEADER_OVERHEAD + len(body.encode("utf-8"))
        quoted = str(node.get("inline_quoted_context") or "")
        if quoted:
            total += len(quoted.encode("utf-8")) + 48
        for att in node.get("attachments") or ():
            if not isinstance(att, Mapping):
                continue
            ext = str(att.get("extracted_text") or "")
            att_bytes = len(ext.encode("utf-8"))
            if att_bytes <= inline_max:
                total += att_bytes + 128
            else:
                total += cls.SIDECAR_LINK_OVERHEAD
        return total

    @staticmethod
    def _headerMap(msg: Mapping[str, Any]) -> Dict[str, str]:
        """Build lowercase RFC 822 header lookup map from msg dictionary."""
        out: Dict[str, str] = {}
        raw_hdrs = msg.get("headers")
        if isinstance(raw_hdrs, Mapping):
            for hk, hv in raw_hdrs.items():
                out[str(hk).strip().lower()] = str(hv or "").strip()
        for key in (
            "list_unsubscribe",
            "list_id",
            "precedence",
            "auto_submitted",
            "content_type",
        ):
            val = str(msg.get(key) or "").strip()
            if val:
                out.setdefault(key.replace("_", "-"), val)
        return out

    @classmethod
    def classifyBulk(cls, msg: Mapping[str, Any]) -> Optional[str]:
        """Return bulk/automated filter category for Mode-2 inbox mail."""
        if str(msg.get("x_rfq_key") or "").strip() or str(
            msg.get("x_wmc_project") or ""
        ).strip():
            return None
        hdrs = cls._headerMap(msg)
        if hdrs.get("list-unsubscribe") or hdrs.get("list-id"):
            return "list_unsubscribe"
        if hdrs.get("precedence", "").lower() in ("bulk", "list", "junk"):
            return "list_unsubscribe"

        subj_low = str(msg.get("subject") or "").strip().lower()
        ctype_low = hdrs.get("content-type", "").lower()
        atts = msg.get("attachments") or ()
        has_ics = any(
            isinstance(a, Mapping)
            and (
                str(a.get("filename") or "").lower().endswith(".ics")
                or "text/calendar"
                in str(a.get("content_type") or "").lower()
            )
            for a in atts
        )
        if (
            "text/calendar" in ctype_low
            or "application/ics" in ctype_low
            or has_ics
            or subj_low.startswith(cls._CAL_PREFIXES)
        ):
            return "calendar_invite"

        body_txt = str(
            msg.get("delta_body") or msg.get("full_body") or msg.get("body") or ""
        ).strip()
        body_low = body_txt.lower()
        if any(p in subj_low for p in cls._OTP_PHRASES) or (
            len(body_low) <= 600
            and any(p in body_low for p in cls._OTP_PHRASES)
        ):
            return "two_factor_auth"

        from_low = str(msg.get("from") or "").strip().lower()
        if any(tok in from_low for tok in cls._RECEIPT_SENDERS) and any(
            p in subj_low for p in cls._RECEIPT_PHRASES
        ):
            return "receipt"

        auto_sub = hdrs.get("auto-submitted", "").lower()
        if any(tok in from_low for tok in cls._NOREPLY_TOKENS) and (
            (auto_sub and auto_sub != "no")
            or any(p in body_low or p in subj_low for p in cls._AUTO_ACK_PHRASES)
        ):
            return "noreply_auto"
        return None

    @classmethod
    def filterInbox(
        cls, messages: Sequence[Mapping[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Partition general-inbox messages into (kept, filtered_noise)."""
        kept: List[Dict[str, Any]] = []
        dropped: List[Dict[str, Any]] = []
        for raw in messages or ():
            if not isinstance(raw, Mapping):
                continue
            item = dict(raw)
            reason = cls.classifyBulk(item)
            if reason is None:
                kept.append(item)
            else:
                item["filter_reason"] = reason
                dropped.append(item)
        return kept, dropped

    def rotateShards(
        self,
        nodes: Sequence[Mapping[str, Any]],
        base_overhead: int = 1024,
    ) -> List[Dict[str, Any]]:
        """Pack complete chronological nodes into <= ~180 KB epoch shards."""
        buckets: List[List[Dict[str, Any]]] = []
        byte_totals: List[int] = []
        cur_nodes: List[Dict[str, Any]] = []
        cur_bytes = max(int(base_overhead), 0)

        for raw in nodes or ():
            node = dict(raw)
            n_bytes = self.estimateBytes(node)
            if cur_nodes and (cur_bytes + n_bytes) > self.epoch_max_bytes:
                buckets.append(cur_nodes)
                byte_totals.append(cur_bytes)
                cur_nodes = [node]
                cur_bytes = max(int(base_overhead), 0) + n_bytes
            else:
                cur_nodes.append(node)
                cur_bytes += n_bytes

        if cur_nodes or not buckets:
            buckets.append(cur_nodes)
            byte_totals.append(cur_bytes if cur_nodes else 0)

        total_shards = len(buckets)
        shards: List[Dict[str, Any]] = []
        for idx, (b_nodes, b_size) in enumerate(
            zip(buckets, byte_totals), 1
        ):
            is_active = idx == total_shards
            fname = (
                "transcript.md"
                if is_active
                else f"transcript_epoch_{idx:03d}.md"
            )
            shards.append(
                {
                    "epoch_index": idx,
                    "epoch_count": total_shards,
                    "filename": fname,
                    "is_active": is_active,
                    "estimated_bytes": b_size,
                    "nodes": b_nodes,
                }
            )
        return shards

    @classmethod
    def _tagChannelItems(
        cls,
        project_slug: str,
        items: Sequence[Mapping[str, Any]],
        channel_kind: str,
        id_fields: Tuple[str, ...],
    ) -> List[Dict[str, Any]]:
        """Normalize and deduplicate items for one Mode-1 source channel."""
        proj_low = str(project_slug or "").strip().lower()
        seen: Set[str] = set()
        tagged: List[Dict[str, Any]] = []
        for idx, raw in enumerate(items or ()):
            if not isinstance(raw, Mapping):
                continue
            msg_proj = str(
                raw.get("x_wmc_project") or raw.get("project_slug") or ""
            ).strip().lower()
            if proj_low and msg_proj and msg_proj != proj_low:
                continue
            uid_val = ""
            for f_name in id_fields:
                cand = str(raw.get(f_name) or "").strip()
                if cand:
                    uid_val = cand
                    break
            if not uid_val:
                digest = hashlib.sha256(
                    repr(sorted(raw.items())).encode("utf-8")
                ).hexdigest()[ : 16]
                uid_val = f"{channel_kind.lower()}-{idx}-{digest}"
            if uid_val in seen:
                continue
            seen.add(uid_val)
            copied = dict(raw)
            copied.setdefault("channel_kind", channel_kind)
            copied["_dedup_id"] = uid_val
            copied["_source_seq"] = idx
            tagged.append(copied)
        return tagged

    def mergeMode1(
        self,
        project_slug: str,
        rfq_key: str,
        emails: Sequence[Mapping[str, Any]] = (),
        call_logs: Sequence[Mapping[str, Any]] = (),
        metacomm_msgs: Sequence[Mapping[str, Any]] = (),
        audiox_meetings: Sequence[Mapping[str, Any]] = (),
    ) -> Dict[str, Any]:
        """Merge all counterparty channels and rotate shards above ~180 KB."""
        merged: List[Dict[str, Any]] = [
            *self._tagChannelItems(
                project_slug, emails, "EMAIL", ("message_id", "uid")
            ),
            *self._tagChannelItems(
                project_slug, call_logs, "CALL_LOG", ("filename", "path")
            ),
            *self._tagChannelItems(
                project_slug,
                metacomm_msgs,
                "METACOMM_MSG",
                ("external_id", "envelope_id", "id"),
            ),
            *self._tagChannelItems(
                project_slug,
                audiox_meetings,
                "AUDIOX_MEETING",
                ("meeting_id", "transcript_rel_path", "meeting_dir"),
            ),
        ]
        merged.sort(
            key=lambda it: (
                float(it.get("timestamp") or 0.0),
                self._KIND_RANK.get(str(it.get("channel_kind")), 9),
                int(it.get("_source_seq") or 0),
                str(it.get("_dedup_id") or ""),
            )
        )
        thrids: Set[str] = set()
        for node in merged:
            node.pop("_source_seq", None)
            tid = str(node.get("gm_thrid") or node.get("thrid") or "").strip()
            if tid:
                thrids.add(tid)
        shards = self.rotateShards(merged)
        return {
            "mode": 1,
            "project_slug": project_slug,
            "rfq_key": rfq_key,
            "gmail_thread_ids": sorted(thrids),
            "nodes": merged,
            "shards": shards,
            "rotated": len(shards) > 1,
        }

    @classmethod
    def buildRefComponents(
        cls, messages: Sequence[Mapping[str, Any]]
    ) -> List[List[Dict[str, Any]]]:
        """Group messages into connected RFC 822 References graph components."""
        items = [dict(m) for m in (messages or ()) if isinstance(m, Mapping)]
        count = len(items)
        if count == 0:
            return []
        parent = list(range(count))

        def _find(idx: int) -> int:
            while parent[idx] != idx:
                parent[idx] = parent[parent[idx]]
                idx = parent[idx]
            return idx

        def _union(left: int, right: int) -> None:
            rl, rr = _find(left), _find(right)
            if rl != rr:
                parent[max(rl, rr)] = min(rl, rr)

        token_owner: Dict[str, int] = {}
        for idx, msg in enumerate(items):
            tokens: List[str] = []
            mid = str(msg.get("message_id") or "").strip()
            if mid:
                tokens.append(f"mid:{mid}")
            for ref in cls.parseRefs(msg.get("in_reply_to")):
                tokens.append(f"mid:{ref}")
            for ref in cls.parseRefs(msg.get("references")):
                tokens.append(f"mid:{ref}")
            if not tokens:
                tid = str(
                    msg.get("gm_thrid") or msg.get("thrid") or ""
                ).strip()
                if tid:
                    tokens.append(f"thrid:{tid}")
            for tok in tokens:
                if tok in token_owner:
                    _union(idx, token_owner[tok])
                else:
                    token_owner[tok] = idx

        grouped: Dict[int, List[Tuple[int, Dict[str, Any]]]] = {}
        for idx, msg in enumerate(items):
            grouped.setdefault(_find(idx), []).append((idx, msg))

        components: List[Tuple[float, int, List[Dict[str, Any]]]] = []
        for pairs in grouped.values():
            pairs.sort(
                key=lambda pr: (
                    float(pr[1].get("timestamp") or 0.0),
                    pr[0],
                )
            )
            ordered = [pr[1] for pr in pairs]
            first_ts = float(ordered[0].get("timestamp") or 0.0)
            components.append((first_ts, pairs[0][0], ordered))
        components.sort(key=lambda entry: (entry[0], entry[1]))
        return [entry[2] for entry in components]

    def _splitComponentEpisodes(
        self, component: Sequence[Dict[str, Any]], gap_sec: float
    ) -> List[Tuple[str, List[Dict[str, Any]]]]:
        """Split one References component on dormancy+shift or ~180 KB cap."""
        episodes: List[Tuple[str, List[Dict[str, Any]]]] = []
        cur_msgs: List[Dict[str, Any]] = []
        cur_bytes = 1024
        cur_reason = "root"
        prev_ts: Optional[float] = None
        prev_subj = ""
        prev_handles: Set[str] = set()

        for msg in component:
            ts = float(msg.get("timestamp") or 0.0)
            norm_subj = self.normalizeSubject(str(msg.get("subject") or ""))
            handles = self.extractHandles(msg)
            m_bytes = self.estimateBytes(msg)

            split_reason = ""
            if cur_msgs:
                is_dormant = (
                    prev_ts is not None
                    and ts > prev_ts
                    and (ts - prev_ts) >= gap_sec
                )
                subj_shift = bool(
                    norm_subj and prev_subj and norm_subj != prev_subj
                )
                part_shift = bool(
                    handles and prev_handles and handles != prev_handles
                )
                if is_dormant and (subj_shift or part_shift):
                    shifts = []
                    if subj_shift:
                        shifts.append("subject_shift")
                    if part_shift:
                        shifts.append("participant_shift")
                    split_reason = f"dormancy_{'+'.join(shifts)}"
                elif (cur_bytes + m_bytes) > self.epoch_max_bytes:
                    split_reason = "epoch_size_cap"

            if split_reason:
                episodes.append((cur_reason, cur_msgs))
                cur_msgs = [msg]
                cur_bytes = 1024 + m_bytes
                cur_reason = split_reason
            else:
                cur_msgs.append(msg)
                cur_bytes += m_bytes

            if ts > 0 or prev_ts is None:
                prev_ts = ts
            if norm_subj:
                prev_subj = norm_subj
            if handles:
                prev_handles = handles

        if cur_msgs:
            episodes.append((cur_reason, cur_msgs))
        return episodes

    def splitMode2(
        self,
        messages: Sequence[Mapping[str, Any]],
        prefilter: bool = True,
        dormancy_days: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Pre-filter Mode-2 inbox noise and split References into episodes."""
        if prefilter:
            kept, filtered = self.filterInbox(messages)
        else:
            kept = [dict(m) for m in (messages or ()) if isinstance(m, Mapping)]
            filtered = []

        eff_days = (
            max(float(dormancy_days), 1.0)
            if dormancy_days is not None
            else self.dormancy_days
        )
        gap_sec = eff_days * self.SECONDS_PER_DAY
        components = self.buildRefComponents(kept)
        episodes_out: List[Dict[str, Any]] = []

        for comp_idx, comp in enumerate(components, 1):
            raw_eps = self._splitComponentEpisodes(comp, gap_sec)
            for ep_seq, (reason, ep_msgs) in enumerate(raw_eps, 1):
                first = ep_msgs[0]
                seed_id = str(
                    first.get("message_id")
                    or first.get("gm_thrid")
                    or f"c{comp_idx}-e{ep_seq}"
                )
                ep_hash = hashlib.sha256(seed_id.encode("utf-8")).hexdigest()[
                    : 10
                ]
                norm_subj = self.normalizeSubject(
                    str(first.get("subject") or "")
                )
                all_handles: Set[str] = set()
                for item in ep_msgs:
                    all_handles.update(self.extractHandles(item))
                episodes_out.append(
                    {
                        "episode_id": f"ep_{comp_idx:03d}_{ep_seq:02d}_{ep_hash}",
                        "component_index": comp_idx,
                        "episode_index": ep_seq,
                        "split_reason": reason,
                        "normalized_subject": norm_subj,
                        "participants": sorted(all_handles),
                        "start_ts": float(ep_msgs[0].get("timestamp") or 0.0),
                        "end_ts": float(ep_msgs[-1].get("timestamp") or 0.0),
                        "estimated_bytes": 1024
                        + sum(self.estimateBytes(m) for m in ep_msgs),
                        "messages": ep_msgs,
                    }
                )

        return {
            "mode": 2,
            "dormancy_days": eff_days,
            "kept_count": len(kept),
            "filtered_count": len(filtered),
            "filtered_messages": filtered,
            "episodes": episodes_out,
        }
