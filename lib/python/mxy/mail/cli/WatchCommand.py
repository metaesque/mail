"""Offline CLI plugin for managing per-campaign rfq watchlists."""

import argparse
import json
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.mail import core  # Paths, ProjectConfig, StateStore, Watchlist


class WatchCommand:
    """Implements offline 'rfq <project> watch {add,list,remove,suggest}'."""

    CLI_SUBCOMMANDS: Tuple[str, ...] = ("watch",)
    CLI_VALUE_FLAGS: Tuple[str, ...] = (
        "--domain",
        "--subject",
        "--message-id",
        "--label",
        "--target",
        "--id",
        "--limit",
        "--email",
        "--note",
    )

    @classmethod
    def syncCliFlags(
        cls, base_subcommands: Sequence[str], value_flags: Set[str]
    ) -> Tuple[str, ...]:
        """Register watch subcommand and value flags onto cli.Parser."""
        value_flags.update(cls.CLI_VALUE_FLAGS)
        out = list(base_subcommands)
        for sub in cls.CLI_SUBCOMMANDS:
            if sub not in out:
                out.append(sub)
        return tuple(out)

    @classmethod
    def registerCli(
        cls,
        subparsers: Any,
        shared_factory: Callable[[], argparse.ArgumentParser],
        fmt_cls: Any,
        sub_epilog: Optional[str] = None,
    ) -> None:
        """Attach offline watch subparser onto the main RFQ CLI parser."""
        sup = argparse.SUPPRESS
        p_watch = subparsers.add_parser(
            "watch",
            parents=[shared_factory()],
            formatter_class=fmt_cls,
            epilog=sub_epilog,
            help="Manage sender, domain, subject, Message-ID, and label watchlists",
        )
        p_watch.set_defaults(
            watch_action="list",
            domain="",
            subject="",
            message_id="",
            label="",
            target="",
            watch_id="",
            watch_json=False,
            watch_apply=False,
        )
        p_watch.add_argument(
            "watch_action",
            nargs="?",
            choices=("add", "list", "remove", "suggest"),
            default="list",
            help="Watchlist action: add, list (default), remove, or suggest",
        )
        p_watch.add_argument(
            "--email", dest="email", type=str, default=sup,
            help="Exact sender or recipient email address to match",
        )
        p_watch.add_argument(
            "--domain", dest="domain", type=str, default=sup,
            help="Corporate domain suffix (freemail wildcards require scoping)",
        )
        p_watch.add_argument(
            "--subject", dest="subject", type=str, default=sup,
            help="Case-insensitive subject phrase to match",
        )
        p_watch.add_argument(
            "--message-id", dest="message_id", type=str, default=sup,
            help="RFC 822 Message-ID matched across Message-ID/In-Reply-To/References",
        )
        p_watch.add_argument(
            "--label", dest="label", type=str, default=sup,
            help="Gmail label name matched against X-GM-LABELS",
        )
        p_watch.add_argument(
            "--target", dest="target", type=str, default=sup,
            help="Optional counterparty rfq_key scope for the rule",
        )
        p_watch.add_argument(
            "--note", dest="note", type=str, default=sup,
            help="Optional human note explaining why the rule exists",
        )
        p_watch.add_argument(
            "--id", dest="watch_id", type=str, default=sup,
            help="Explicit rule ID (used by add or remove)",
        )
        p_watch.add_argument(
            "--limit", dest="limit", type=int, default=sup,
            help="Maximum number of offline suggestions to display (default: 20)",
        )
        p_watch.add_argument(
            "--json", dest="watch_json", action="store_true", default=sup,
            help="Emit machine-readable JSON output for list or suggest",
        )
        p_watch.add_argument(
            "--apply", dest="watch_apply", action="store_true", default=sup,
            help="Persist suggested rules directly into watchlist.json",
        )

    @staticmethod
    def _failTwo(message: str) -> None:
        """Print formatted error to stderr and exit with status 2."""
        print(f"ERROR: {message}", file=sys.stderr)
        sys.exit(2)

    @staticmethod
    def _describeMatchers(rule: Mapping[str, Any]) -> str:
        """Format populated matcher dimensions for human-readable output."""
        parts: List[str] = []
        for field in ("email", "domain", "subject", "message_id", "label"):
            val = str(rule.get(field) or "").strip()
            if val:
                parts.append(f"{field}={val}")
        return ", ".join(parts) or "(empty)"

    @classmethod
    def formatRules(
        cls,
        rules: Sequence[Mapping[str, Any]],
        project_slug: str = "",
        heading: str = "WATCHLIST RULES",
    ) -> str:
        """Render backtick-free summary lines for watchlist rules or proposals."""
        title = f"{heading} ({project_slug})" if project_slug else heading
        lines = [f"{title} - {len(rules)} rule(s)"]
        if not rules:
            lines.append("  (none configured)")
            return "\n".join(lines)
        for rule in rules:
            rid = str(rule.get("id") or "-")
            src = str(rule.get("source") or "watchlist")
            matchers = cls._describeMatchers(rule)
            target = str(rule.get("target_key") or "*")
            tail = str(rule.get("reason") or rule.get("note") or "").strip()
            suffix = f" | {tail}" if tail else ""
            lines.append(f"  [{rid}] ({src}) target={target} | {matchers}{suffix}")
        return "\n".join(lines)

    @classmethod
    def _runList(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        wl: core.Watchlist,
    ) -> List[Dict[str, Any]]:
        """List merged rfq_config.json and watchlist.json rules."""
        rules = wl.loadMerged()
        if getattr(args, "watch_json", False):
            print(json.dumps(rules, indent=2))
        else:
            print(cls.formatRules(rules, project_slug=cfg.project_slug))
            if paths.watchlistPath.is_file():
                print(f"  Output: {paths.formatRel(paths.watchlistPath)}")
        return rules

    @classmethod
    def _runAdd(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        wl: core.Watchlist,
    ) -> Dict[str, Any]:
        """Validate and add a rule to project/data/mail/watchlist.json."""
        try:
            rule = wl.addRule(
                email=str(getattr(args, "email", "") or ""),
                domain=str(getattr(args, "domain", "") or ""),
                subject=str(getattr(args, "subject", "") or ""),
                message_id=str(getattr(args, "message_id", "") or ""),
                label=str(getattr(args, "label", "") or ""),
                target_key=str(getattr(args, "target", "") or ""),
                note=str(getattr(args, "note", "") or ""),
                rule_id=str(getattr(args, "watch_id", "") or ""),
            )
        except ValueError as err:
            cls._failTwo(str(err))
        print(
            f"Added watchlist rule [{rule['id']}]: {cls._describeMatchers(rule)}"
        )
        print(f"  Output: {paths.formatRel(paths.watchlistPath)}")
        return rule

    @classmethod
    def _runRemove(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        wl: core.Watchlist,
    ) -> List[Dict[str, Any]]:
        """Remove mutable rule(s) from watchlist.json without touching config."""
        try:
            removed = wl.removeRule(
                rule_id=str(getattr(args, "watch_id", "") or ""),
                email=str(getattr(args, "email", "") or ""),
                domain=str(getattr(args, "domain", "") or ""),
                subject=str(getattr(args, "subject", "") or ""),
                message_id=str(getattr(args, "message_id", "") or ""),
                label=str(getattr(args, "label", "") or ""),
            )
        except ValueError as err:
            cls._failTwo(str(err))
        if not removed:
            print("No matching mutable rules found in watchlist.json.")
            return []
        print(f"Removed {len(removed)} rule(s) from watchlist.json.")
        print(f"  Output: {paths.formatRel(paths.watchlistPath)}")
        return removed

    @classmethod
    def _runSuggest(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        wl: core.Watchlist,
        records: Sequence[Mapping[str, Any]],
        state: Mapping[str, Any],
        uid_cache: Mapping[str, Any],
    ) -> List[Dict[str, Any]]:
        """Propose unseen watchlist rules offline and optionally persist them."""
        raw_lim = getattr(args, "limit", None)
        lim = int(raw_lim) if raw_lim is not None else 20
        proposals = wl.suggestRules(
            state=state, uid_cache=uid_cache, records=records, limit=lim
        )
        if getattr(args, "watch_apply", False) and proposals:
            for prop in proposals:
                wl.addRule(
                    email=str(prop.get("email") or ""),
                    domain=str(prop.get("domain") or ""),
                    subject=str(prop.get("subject") or ""),
                    message_id=str(prop.get("message_id") or ""),
                    label=str(prop.get("label") or ""),
                    target_key=str(prop.get("target_key") or ""),
                    note=str(prop.get("reason") or ""),
                )
        if getattr(args, "watch_json", False):
            print(json.dumps(proposals, indent=2))
        else:
            print(
                cls.formatRules(
                    proposals,
                    project_slug=cfg.project_slug,
                    heading="SUGGESTED WATCHLIST RULES",
                )
            )
            if getattr(args, "watch_apply", False) and proposals:
                print(
                    f"Applied {len(proposals)} suggested rule(s) to watchlist.json."
                )
                print(f"  Output: {paths.formatRel(paths.watchlistPath)}")
        return proposals

    @classmethod
    def dispatchCli(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        records: Sequence[Mapping[str, Any]],
        state: Mapping[str, Any],
        uid_cache: Mapping[str, Any],
    ) -> Any:
        """Execute offline watch add, list, remove, or suggest sub-verb."""
        _ = store
        wl = core.Watchlist(paths, config=cfg)
        action = str(getattr(args, "watch_action", "list") or "list").strip()
        if action == "add":
            return cls._runAdd(args, paths, wl)
        if action == "remove":
            return cls._runRemove(args, paths, wl)
        if action == "suggest":
            return cls._runSuggest(
                args, paths, cfg, wl, records, state, uid_cache
            )
        return cls._runList(args, paths, cfg, wl)
