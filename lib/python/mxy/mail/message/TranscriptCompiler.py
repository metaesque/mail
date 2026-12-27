"""Deterministic YAML + 6-kind multi-channel RFQ transcript.md compiler."""

"""Deterministic YAML + 6-kind multi-channel RFQ transcript.md compiler."""

import email.utils
import hashlib
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.mail import core  # Paths, ProjectConfig

from .EpisodePartitioner import EpisodePartitioner
from .MailParser import MailParser
from .SidecarWriter import SidecarWriter


class TranscriptCompiler:
    """Compiles multi-channel RFQ histories into SHA-256-verified transcripts."""

    SCHEMA_VERSION: int = 1
    NODE_KINDS: Tuple[str, ...] = (
        "EMAIL_OUTBOUND",
        "EMAIL_INBOUND",
        "DSN_BOUNCE",
        "CALL_LOG",
        "METACOMM_MSG",
        "AUDIOX_MEETING",
    )
    _ACK_MAX_CHARS: int = 96
    _ACK_RE = re.compile(
        r"^(?:many\s+thanks|thank\s+you(?:\s+very\s+much|\s+so\s+much)?"
        r"|thanks(?:\s+again|\s+a\s+lot)?|thx|ty|received(?:\s+with\s+thanks)?"
        r"|got\s+it|noted(?:\s+with\s+thanks)?|acknowledged|ack"
        r"|sounds\s+good|looks\s+good|will\s+do|copy\s+that|understood"
        r"|ok(?:ay)?|perfect|great)(?:\s+[A-Za-z]{2,20})?$",
        re.IGNORECASE,
    )
    _AUDIOX_PATH_RE = re.compile(r"([A-Za-z0-9_.-]+/data/audio/meetings/[A-Za-z0-9_./-]+)")

    def __init__(
        self, paths: core.Paths, config: Optional[core.ProjectConfig] = None,
        sidecar_writer: Optional[SidecarWriter] = None,
        partitioner: Optional[EpisodePartitioner] = None
    ) -> None:
        """Bind workspace paths, campaign config, sidecar writer, and splitter."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self.sidecars = sidecar_writer or SidecarWriter(paths=paths)
        self.partitioner = partitioner or EpisodePartitioner()

    @staticmethod
    def personSlug(raw_name: str, fallback_handle: str = "") -> str:
        """Normalize display name or handle local-part into person__slug."""
        seed = str(raw_name or "").strip()
        if not seed or "@" in seed:
            handle = str(fallback_handle or seed).strip().lower()
            seed = handle.split("@", 1)[0] if "@" in handle else handle
        slug = re.sub(r"[^a-z0-9]+", "_", seed.lower()).strip("_")
        if not slug:
            slug = "contact"
        return slug if slug.startswith("person__") else f"person__{slug}"

    @classmethod
    def isBareAck(cls, text: str) -> bool:
        """Return True when prose is a short courtesy ack with zero facts."""
        lines: List[str] = []
        stop_prefixes = ("sent from my ", "best,", "regards,", "cheers,")
        for raw_ln in str(text or "").splitlines():
            s = raw_ln.strip()
            if not s or s.startswith(">"):
                continue
            if s in ("--", "---") or s.lower().startswith(stop_prefixes):
                break
            lines.append(s)
        joined = " ".join(lines).strip()
        if not joined or len(joined) > cls._ACK_MAX_CHARS:
            return False
        joined = re.sub(
            r"^(?:hi|hello|dear)\s+[A-Za-z]+[!,]?\s*", "", joined, flags=re.I
        ).strip()
        if not joined:
            return True
        clauses = [c.strip() for c in re.split(r"[,;.!]+", joined) if c.strip()]
        return bool(clauses) and all(cls._ACK_RE.match(c) for c in clauses)

    @classmethod
    def isSubstantive(cls, node: Mapping[str, Any]) -> bool:
        """Return True when node advances last_substantive_node_id."""
        kind = str(node.get("kind") or "")
        if kind == "DSN_BOUNCE" or bool(node.get("is_ooo")):
            return False
        if kind in ("CALL_LOG", "AUDIOX_MEETING"):
            return bool(
                str(node.get("body") or "").strip()
                or str(node.get("audiox_transcript") or "").strip()
            )
        if node.get("attachments"):
            return True
        body = str(node.get("body") or "").strip()
        if not body:
            return False
        return not cls.isBareAck(body)

    @classmethod
    def _yamlScalar(cls, val: Any) -> str:
        """Format deterministic JSON-compatible YAML scalar literal."""
        if val is None:
            return "null"
        if isinstance(val, bool):
            return "true" if val else "false"
        if isinstance(val, (int, float)):
            return str(val)
        txt = str(val)
        escaped = (
            txt.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
        )
        return f'"{escaped}"'

    @classmethod
    def _emitYamlValue(cls, key: str, val: Any, indent: int = 0) -> List[str]:
        """Recursively serialize dict, list, or scalar under YAML key."""
        pad = " " * indent
        if isinstance(val, Mapping):
            if not val:
                return [f"{pad}{key}: {{}}"]
            out = [f"{pad}{key}:"]
            for sub_k, sub_v in val.items():
                fmt_k = (
                    sub_k
                    if re.match(r"^[A-Za-z0-9_.-]+$", str(sub_k))
                    else cls._yamlScalar(sub_k)
                )
                out.extend(cls._emitYamlValue(str(fmt_k), sub_v, indent + 2))
            return out
        if isinstance(val, (list, tuple)):
            if not val:
                return [f"{pad}{key}: []"]
            out = [f"{pad}{key}:"]
            for item in val:
                if isinstance(item, Mapping):
                    items_l = list(item.items())
                    if not items_l:
                        out.append(f"{pad}  - {{}}")
                        continue
                    k0, v0 = items_l[0]
                    out.append(f"{pad}  - {k0}: {cls._yamlScalar(v0)}")
                    for kn, vn in items_l[1 : ]:
                        out.append(f"{pad}    {kn}: {cls._yamlScalar(vn)}")
                else:
                    out.append(f"{pad}  - {cls._yamlScalar(item)}")
            return out
        return [f"{pad}{key}: {cls._yamlScalar(val)}"]

    @classmethod
    def formatYaml(cls, meta: Mapping[str, Any]) -> str:
        """Render deterministic YAML frontmatter fence from ordered mapping."""
        lines = ["---"]
        for key, val in meta.items():
            lines.extend(cls._emitYamlValue(str(key), val, indent=0))
        lines.append("---")
        return "\n".join(lines)

    def _upsertParticipant(
        self,
        registry: Dict[str, Dict[str, str]],
        handle: str,
        disp_name: str,
        record: Mapping[str, Any],
        self_addrs: Set[str],
    ) -> None:
        """Insert or enrich one normalized handle in participants map."""
        clean_h = str(handle or "").strip().lower()
        if not clean_h:
            return
        is_self = clean_h in self_addrs
        self_name = self.config.sender_display.split("<", 1)[0].strip()
        v_name = str(record.get("vendor_name") or "")
        def_org = (
            str(record.get("sender_company") or self.config.report_title)
            if is_self
            else (v_name or str(record.get("org") or ""))
        )
        def_role = (
            "sender" if is_self else str(record.get("primary_category") or "vendor")
        )
        rec_pid = str(record.get("person_id") or "").strip()
        if not is_self and rec_pid:
            p_slug = rec_pid if rec_pid.startswith("person__") else f"person__{rec_pid}"
        else:
            seed_name = disp_name or (self_name if is_self else v_name)
            p_slug = self.personSlug(seed_name, clean_h)
        prior = registry.get(clean_h)
        chosen = (
            disp_name.strip()
            or (prior["display_name"] if prior else "")
            or (self_name if is_self else (v_name or clean_h))
        )
        registry[clean_h] = {
            "display_name": chosen,
            "org": prior["org"] if prior and prior["org"] else def_org,
            "role": prior["role"] if prior and prior["role"] else def_role,
            "person_slug": p_slug,
        }

    def buildParticipants(
        self,
        record: Mapping[str, Any],
        nodes: Sequence[Mapping[str, Any]],
    ) -> Dict[str, Dict[str, str]]:
        """Build deterministic handle-to-identity participants dictionary."""
        self_addrs = self.config.selfAddresses()
        reg: Dict[str, Dict[str, str]] = {}
        seed_hdrs = [
            self.config.sender_display,
            str(record.get("to") or ""),
            str(record.get("effective_cc") or ""),
        ]
        for disp, addr in email.utils.getaddresses(seed_hdrs):
            if addr:
                self._upsertParticipant(reg, addr, disp, record, self_addrs)
        phones_raw = str(record.get("phones") or "").strip()
        if phones_raw and phones_raw not in ("—", "-"):
            v_lbl = str(record.get("vendor_name") or "")
            for ph in re.split(r"[,;/|]+", phones_raw):
                if ph.strip():
                    self._upsertParticipant(
                        reg, f"tel:{ph.strip()}", v_lbl, record, self_addrs
                    )
        for node in nodes:
            node_hdrs = [str(node.get(k) or "") for k in ("from", "to", "cc")]
            for disp, addr in email.utils.getaddresses(node_hdrs):
                if addr:
                    self._upsertParticipant(reg, addr, disp, record, self_addrs)
            ch = str(node.get("channel") or "metacomm").strip().lower()
            for h_key in ("sender_handle", "recipient_handle"):
                hv = str(node.get(h_key) or "").strip()
                if hv:
                    tag = hv if ("@" in hv or ":" in hv) else f"{ch}:{hv}"
                    self._upsertParticipant(reg, tag, "", record, self_addrs)
        return {k: reg[k] for k in sorted(reg)}

    @staticmethod
    def _extractInlineAnchor(msg: Mapping[str, Any]) -> str:
        """Extract fenced quoted anchor block when inline replies were used."""
        explicit = str(msg.get("inline_quoted_context") or "").strip()
        if explicit:
            return explicit
        full_b = str(msg.get("full_body") or "")
        delta_b = str(msg.get("delta_body") or "")
        if not full_b or not MailParser.hasInlineCue(full_b):
            return ""
        quoted = [
            ln for ln in (delta_b or full_b).splitlines() if ln.lstrip().startswith(">")
        ]
        return "\n".join(quoted).strip()

    def _resolveAudioxRel(self, raw_ref: str) -> str:
        """Resolve an AudioX folder or transcript reference to workspace rel."""
        clean = str(raw_ref or "").strip().rstrip(".,;)")
        if not clean:
            return ""
        cand = Path(clean)
        if not cand.is_absolute():
            cand = (self.paths.projects_root / clean).resolve()
        tx_cand = cand if cand.name == "transcript.md" else cand / "transcript.md"
        return self.paths.formatRel(tx_cand)

    def _normalizeSingleNode(
        self, idx: int, raw: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Convert one merged channel record into a canonical DAG node dict."""
        nid = f"n{idx:04d}"
        ch_kind = str(raw.get("channel_kind") or "EMAIL")
        ts = float(raw.get("timestamp") or 0.0)
        if ch_kind == "EMAIL":
            d_tag = str(raw.get("direction") or "")
            kind = (
                "DSN_BOUNCE"
                if d_tag == "BOUNCE_DSN"
                else ("EMAIL_OUTBOUND" if d_tag == "WADE_OUTBOUND" else "EMAIL_INBOUND")
            )
            raw_b = str(
                raw.get("full_body") or raw.get("delta_body") or raw.get("body") or ""
            )
            ext_id = str(raw.get("message_id") or raw.get("uid") or f"email-{idx:04d}").strip()
            return {
                "node_id": nid, "kind": kind, "external_id": ext_id, "timestamp": ts,
                "date": str(raw.get("date") or ""), "from": str(raw.get("from") or ""),
                "to": str(raw.get("to") or ""), "cc": str(raw.get("cc") or ""),
                "subject": str(raw.get("subject") or ""),
                "in_reply_to": str(raw.get("in_reply_to") or ""),
                "references": EpisodePartitioner.parseRefs(raw.get("references")),
                "gm_thrid": str(raw.get("gm_thrid") or raw.get("thrid") or ""),
                "headers": dict(raw.get("headers") or {}),
                "body": str(raw.get("delta_body") or raw_b),
                "raw_body_sha256": SidecarWriter.textDigest(raw_b),
                "inline_anchor": self._extractInlineAnchor(raw),
                "attachments": list(raw.get("attachments") or ()),
                "bounced_emails": list(raw.get("bounced_emails") or ()),
                "bounce_reason": str(raw.get("bounce_reason") or ""),
                "is_ooo": d_tag == "VENDOR_OOO",
            }
        if ch_kind == "CALL_LOG":
            txt = str(raw.get("text") or raw.get("body") or "")
            m_ax = self._AUDIOX_PATH_RE.search(txt)
            ax_rel = self._resolveAudioxRel(m_ax.group(1)) if m_ax else ""
            c_kind = "AUDIOX_MEETING" if ax_rel and not raw.get("keep_call_kind") else "CALL_LOG"
            return {
                "node_id": nid, "kind": c_kind,
                "external_id": str(raw.get("filename") or f"call_{idx:04d}.md"),
                "timestamp": ts, "date": str(raw.get("date") or ""), "body": txt,
                "raw_body_sha256": SidecarWriter.textDigest(txt),
                "audiox_transcript": ax_rel, "attachments": [],
            }
        if ch_kind == "METACOMM_MSG":
            body_m = str(raw.get("body") or raw.get("text") or "")
            ext_m = str(raw.get("external_id") or raw.get("envelope_id") or f"mc-{idx:04d}")
            return {
                "node_id": nid, "kind": "METACOMM_MSG", "external_id": ext_m,
                "channel": str(raw.get("channel") or "web"),
                "direction": str(raw.get("direction") or "inbound"),
                "sender_handle": str(raw.get("sender_handle") or ""),
                "recipient_handle": str(raw.get("recipient_handle") or ""),
                "timestamp": ts, "date": str(raw.get("created_at") or raw.get("date") or ""),
                "subject": str(raw.get("subject") or ""), "body": body_m,
                "raw_body_sha256": SidecarWriter.textDigest(body_m),
                "attachments": [],
            }
        body_a = str(raw.get("summary") or raw.get("notes") or raw.get("body") or "")
        ax_link = self._resolveAudioxRel(
            str(raw.get("transcript_rel_path") or raw.get("meeting_dir") or "")
        )
        return {
            "node_id": nid, "kind": "AUDIOX_MEETING",
            "external_id": str(raw.get("meeting_id") or ax_link or f"audiox-{idx:04d}"),
            "timestamp": ts, "date": str(raw.get("date") or ""), "body": body_a,
            "raw_body_sha256": SidecarWriter.textDigest(body_a or ax_link),
            "audiox_transcript": ax_link, "attachments": [],
        }

    def compileNodes(
        self, merged_items: Sequence[Mapping[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], str]:
        """Build canonical nodes, causal dag_edges, and substantive watermark."""
        nodes: List[Dict[str, Any]] = []
        ext_to_nid: Dict[str, str] = {}
        edges: List[Dict[str, str]] = []
        seen_edges: Set[Tuple[str, str, str]] = set()
        last_sub = ""

        for idx, raw in enumerate(merged_items, 1):
            node = self._normalizeSingleNode(idx, raw)
            nid = node["node_id"]
            if self.isSubstantive(node):
                last_sub = nid
            parent_ids: List[Tuple[str, str]] = []
            irt = str(node.get("in_reply_to") or "").strip()
            if irt and irt in ext_to_nid:
                parent_ids.append((ext_to_nid[irt], "in_reply_to"))
            for ref in node.get("references") or ():
                if ref in ext_to_nid and ext_to_nid[ref] != nid:
                    if not any(p[0] == ext_to_nid[ref] for p in parent_ids):
                        parent_ids.append((ext_to_nid[ref], "references"))
            if not parent_ids and nodes:
                parent_ids.append((nodes[-1]["node_id"], "chronological"))
            for src_id, edge_kind in parent_ids:
                sig = (src_id, nid, edge_kind)
                if src_id != nid and sig not in seen_edges:
                    seen_edges.add(sig)
                    edges.append(
                        {"from": src_id, "to": nid, "kind": edge_kind}
                    )
            ext_key = str(node.get("external_id") or "").strip()
            if ext_key:
                ext_to_nid[ext_key] = nid
            nodes.append(node)
        return nodes, edges, last_sub

    def _renderNodeBlock(
        self,
        rfq_key: str,
        node: Mapping[str, Any],
        vendor_dir: Optional[Path],
    ) -> List[str]:
        """Render one immutable Markdown node section with headers and body."""
        nid = node["node_id"]
        kind = node["kind"]
        dt_lbl = str(node.get("date") or "unknown")
        lines: List[str] = [f"## [{nid}] {kind} — {dt_lbl}"]

        if kind in ("EMAIL_OUTBOUND", "EMAIL_INBOUND", "DSN_BOUNCE"):
            hdr_lines = [
                f"Date: {node.get('date') or ''}",
                f"From: {node.get('from') or ''}",
                f"To: {node.get('to') or ''}",
            ]
            if node.get("cc"):
                hdr_lines.append(f"Cc: {node['cc']}")
            hdr_lines.append(f"Subject: {node.get('subject') or ''}")
            hdr_lines.append(f"Message-ID: {node.get('external_id') or ''}")
            if node.get("in_reply_to"):
                hdr_lines.append(f"In-Reply-To: {node['in_reply_to']}")
            if node.get("references"):
                hdr_lines.append(
                    f"References: {' '.join(node['references'])}"
                )
            if node.get("gm_thrid"):
                hdr_lines.append(f"X-GM-THRID: {node['gm_thrid']}")
            if node.get("is_ooo"):
                hdr_lines.append("X-WMC-Auto-Reply: VENDOR_OOO")
            if kind == "DSN_BOUNCE" and node.get("bounced_emails"):
                hdr_lines.append(
                    f"X-Failed-Recipients: {', '.join(node['bounced_emails'])}"
                )
            extra_hdrs = node.get("headers") or {}
            for hk in sorted(extra_hdrs):
                hdr_lines.append(f"{hk}: {extra_hdrs[hk]}")
            hdr_lines.append(f"Raw-Body-SHA256: {node['raw_body_sha256']}")
            lines.extend(["```rfc822", *hdr_lines, "```"])
            if node.get("inline_anchor"):
                lines.extend(
                    [
                        "### Quoted Inline Context",
                        "```quote",
                        str(node["inline_anchor"]),
                        "```",
                    ]
                )
        else:
            lines.append(f"* **Source-ID:** {node.get('external_id') or ''}")
            if kind == "METACOMM_MSG":
                lines.append(
                    f"* **Channel:** {node.get('channel')} "
                    f"({node.get('direction')}: {node.get('sender_handle')} -> "
                    f"{node.get('recipient_handle')})"
                )
            if node.get("audiox_transcript"):
                lines.append(
                    f"* **AudioX-Transcript:** {node['audiox_transcript']}"
                )
            lines.append(f"* **Raw-Body-SHA256:** {node['raw_body_sha256']}")

        body_txt = str(node.get("body") or "").rstrip("\n")
        if body_txt:
            lines.extend(["```text", body_txt, "```"])
        for att in node.get("attachments") or ():
            if isinstance(att, Mapping):
                att_lines, _ = self.sidecars.renderBlock(
                    rfq_key,
                    att,
                    vendor_dir=vendor_dir,
                    message_id=str(node.get("external_id") or ""),
                )
                lines.extend(att_lines)
        return lines

    def renderShard(
        self,
        frontmatter: Mapping[str, Any],
        rfq_key: str,
        nodes: Sequence[Mapping[str, Any]],
        vendor_dir: Optional[Path] = None,
    ) -> str:
        """Render complete YAML frontmatter plus chronological node sections."""
        chunks: List[str] = [self.formatYaml(frontmatter)]
        for node in nodes:
            chunks.append(
                "\n".join(self._renderNodeBlock(rfq_key, node, vendor_dir))
            )
        return "\n\n".join(chunks).rstrip() + "\n"

    def compileRecord(
        self,
        record: Mapping[str, Any],
        t_state: Optional[Mapping[str, Any]] = None,
        emails: Sequence[Mapping[str, Any]] = (),
        call_logs: Sequence[Mapping[str, Any]] = (),
        metacomm_msgs: Sequence[Mapping[str, Any]] = (),
        audiox_meetings: Sequence[Mapping[str, Any]] = (),
        last_synced_at: str = "",
        last_analyzed_node_id: str = "",
        vendor_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Compile frontmatter, nodes, and rotated shards for one RFQ record."""
        key = str(record["key"])
        t_st = dict(t_state or {})
        proj = self.config.project_slug
        prim_cat = str(
            record.get("primary_category")
            or ("advisor" if str(record.get("mode")) == "outreach" else "vendor")
        )
        raw_roles = record.get("roles")
        roles = (
            [str(r) for r in raw_roles if str(r).strip()]
            if isinstance(raw_roles, (list, tuple))
            else [prim_cat]
        )
        policy = self.config.resolvePolicy(
            prim_cat, roles=roles, nda_signed=bool(record.get("nda_signed", False)),
            explicit_opsec_tier=record.get("opsec_tier"),
            extra_forbidden=tuple(record.get("forbidden_outbound_substrings") or ()),
        )
        merged = self.partitioner.mergeMode1(
            project_slug=proj, rfq_key=key, emails=emails, call_logs=call_logs,
            metacomm_msgs=metacomm_msgs, audiox_meetings=audiox_meetings,
        )
        nodes, edges, last_sub = self.compileNodes(merged["nodes"])
        st_thrids = (str(t).strip() for t in (t_st.get("gm_thrids") or ()) if str(t).strip())
        thrids = sorted({*merged["gmail_thread_ids"], *st_thrids})
        analyzed_id = str(last_analyzed_node_id or t_st.get("last_analyzed_node_id") or "")
        participants = self.buildParticipants(record, nodes)
        shards_raw = self.partitioner.rotateShards(nodes)
        epoch_files = [s["filename"] for s in shards_raw if not s["is_active"]]
        forb = list(policy.get("forbidden_outbound_substrings") or ())
        s_comp = str(record.get("sender_company") or self.config.report_title)
        rendered_shards: List[Dict[str, Any]] = []

        for shard in shards_raw:
            fm: Dict[str, Any] = {
                "schema_version": self.SCHEMA_VERSION, "project_slug": proj, "rfq_key": key,
                "counterparty_name": str(record.get("vendor_name") or key),
                "sender_company": s_comp, "primary_category": prim_cat, "roles": roles,
                "opsec_tier": int(policy.get("opsec_tier", 1)),
                "forbidden_outbound_substrings": forb,
                "last_synced_at": str(last_synced_at or ""),
                "last_substantive_node_id": last_sub or None,
                "last_analyzed_node_id": analyzed_id or None,
                "gmail_thread_ids": thrids, "epoch_index": shard["epoch_index"],
                "epoch_count": shard["epoch_count"], "archived_epochs": epoch_files,
                "participants": participants, "dag_edges": edges,
            }
            body = self.renderShard(fm, key, shard["nodes"], vendor_dir=vendor_dir)
            rendered_shards.append({**shard, "frontmatter": fm, "content": body})

        return {
            "rfq_key": key, "nodes": nodes, "dag_edges": edges,
            "last_substantive_node_id": last_sub, "last_analyzed_node_id": analyzed_id,
            "gmail_thread_ids": thrids, "participants": participants,
            "shards": rendered_shards,
        }

    @staticmethod
    def _cleanupLegacyThread(
        transcript_p: Path,
        legacy_p: Path,
        expected_sha: str,
        symlink_legacy: bool,
    ) -> str:
        """Remove or symlink legacy thread.md only after SHA-256 verification."""
        if not transcript_p.is_file():
            raise IOError(f"Missing transcript.md at {transcript_p}")
        disk_sha = hashlib.sha256(transcript_p.read_bytes()).hexdigest()
        if disk_sha != expected_sha:
            raise IOError(
                f"Refusing legacy cleanup on SHA-256 mismatch for {transcript_p}"
            )
        had_legacy = legacy_p.exists() or legacy_p.is_symlink()
        if had_legacy:
            legacy_p.unlink()
        if symlink_legacy:
            legacy_p.symlink_to(transcript_p.name)
            return "symlinked"
        return "removed" if had_legacy else "none"

    def writeTranscript(
        self,
        record: Mapping[str, Any],
        t_state: Optional[Dict[str, Any]] = None,
        emails: Sequence[Mapping[str, Any]] = (),
        call_logs: Sequence[Mapping[str, Any]] = (),
        metacomm_msgs: Sequence[Mapping[str, Any]] = (),
        audiox_meetings: Sequence[Mapping[str, Any]] = (),
        last_synced_at: str = "",
        last_analyzed_node_id: str = "",
        symlink_legacy: bool = False,
        vendor_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Atomically persist transcript.md (+ epochs) and retire thread.md."""
        key = str(record["key"])
        v_dir = Path(vendor_dir) if vendor_dir is not None else self.paths.transcriptPath(key).parent
        compiled = self.compileRecord(
            record, t_state=t_state, emails=emails, call_logs=call_logs,
            metacomm_msgs=metacomm_msgs, audiox_meetings=audiox_meetings,
            last_synced_at=last_synced_at, last_analyzed_node_id=last_analyzed_node_id,
            vendor_dir=v_dir,
        )
        written_files: List[Path] = []
        active_sha = ""
        transcript_p = v_dir / core.Paths.TRANSCRIPT_FILENAME
        for shard in compiled["shards"]:
            out_p = v_dir / shard["filename"]
            sha = SidecarWriter.writeAtomicSha256(out_p, shard["content"])
            written_files.append(out_p)
            if shard["is_active"]:
                active_sha = sha
        legacy_p = v_dir / core.Paths.LEGACY_THREAD_FILENAME
        legacy_action = self._cleanupLegacyThread(
            transcript_p, legacy_p, active_sha, symlink_legacy
        )
        if isinstance(t_state, dict):
            t_state["last_substantive_node_id"] = compiled["last_substantive_node_id"] or None
            t_state["transcript_sha256"] = active_sha
        return {
            "rfq_key": key, "transcript_path": transcript_p, "sha256": active_sha,
            "written_files": written_files, "node_count": len(compiled["nodes"]),
            "last_substantive_node_id": compiled["last_substantive_node_id"],
            "legacy_action": legacy_action,
        }

    def migrateLegacyMd(
        self,
        record: Mapping[str, Any],
        legacy_path: Path,
        last_synced_at: str = "",
        symlink_legacy: bool = False,
    ) -> Dict[str, Any]:
        """Losslessly wrap an uncached legacy thread.md into transcript.md."""
        raw_legacy = legacy_path.read_text(encoding="utf-8", errors="replace")
        st = legacy_path.stat()
        return self.writeTranscript(
            record,
            call_logs=[
                {
                    "filename": "legacy_thread_snapshot.md",
                    "timestamp": st.st_mtime,
                    "date": last_synced_at or "legacy",
                    "text": raw_legacy,
                }
            ],
            last_synced_at=last_synced_at,
            symlink_legacy=symlink_legacy,
            vendor_dir=legacy_path.parent,
        )
