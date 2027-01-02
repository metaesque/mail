"""Categorized two-level CLI router with dnd-style help and REPL dispatch."""

from pathlib import Path
import sys
from typing import (
    Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Set, TextIO,
    Tuple,
)

from mxy.mail import core  # Paths

from .Dispatcher import Dispatcher
from .Parser import Parser
from .ShellRepl import ShellRepl


class Router:
    """Routes categorized mmail commands, dnd help, shell REPL, and legacy."""

    TAGLINE: str = "The CLI for Metaxy Mail & Stakeholder Outreach."
    HELP_COL: int = 27
    HELP_TOKENS: FrozenSet[str] = frozenset({"-h", "--help", "helpsh"})
    HELP_FLAGS: FrozenSet[str] = frozenset({"-h", "--help"})
    SHELL_TOKENS: FrozenSet[str] = frozenset({"shell", "sh"})
    PROJECT_FLAGS: FrozenSet[str] = frozenset({"-p", "--project"})
    EXTRA_VALUE_FLAGS: FrozenSet[str] = frozenset({
        "-p", "--project", "--target", "--domain", "--days", "--mailbox",
        "--user", "--out", "--json-out", "--md-out", "--max-wave-bytes",
        "--max-wave-items", "--max-waves", "--gear", "--variance-pct",
        "--label", "--sender", "--subject", "--message-id", "--rule-id",
    })
    CATEGORIES: Tuple[Dict[str, Any], ...] = (
        {
            "name": "inbox",
            "alias": "in",
            "desc": "Inspect status, sync IMAP, inspect threads, and watchlists",
            "require_project": True,
            "subs": (
                ("status", "st", "status", "Hierarchical category and BOM status report"),
                ("sync", "sy", "sync", "Sync Gmail IMAP replies and attachments"),
                ("show", "s", "show", "Inspect synced emails, calls, and summary"),
                ("ack", "", "ack", "Mark a counterparty thread complete for now"),
                ("watch", "w", "watch", "Manage sender, domain, and thread watchlists"),
            ),
        },
        {
            "name": "outreach",
            "alias": "out",
            "desc": "Preview, stage, draft, nudge, and send outbound mail",
            "require_project": True,
            "subs": (
                ("preview", "pr", "preview", "Render local .txt/.html outbound previews"),
                ("stage", "sg", "stage", "Stage initial outreach drafts in Gmail"),
                ("draft", "dr", "draft", "Stage threaded reply drafts from JSON"),
                ("nudge", "nu", "nudge", "Stage follow-up drafts on stalled threads"),
                ("send", "", "send", "Send unsent outreach via SMTP (TTY lock)"),
            ),
        },
        {
            "name": "calls",
            "alias": "cal",
            "desc": "Run phone queues, log call notes, and add contacts",
            "require_project": True,
            "subs": (
                ("queue", "q", "calls", "Prioritized phone call queue and scripts"),
                ("log", "l", "log", "Record call notes, audiox, or email updates"),
                ("add", "", "add", "Upsert a stakeholder in project contacts"),
            ),
        },
        {
            "name": "corpus",
            "alias": "co",
            "desc": "Export cockpit summaries, corpus waves, and next steps",
            "require_project": True,
            "subs": (
                ("cockpit", "cp", "cockpit", "Export Gate-1 viability cockpit summary"),
                ("prep-cycle", "pc", "prep-cycle", "Package replies into pending cycle spec"),
                ("export", "ex", "export-corpus", "Export corpus waves and stitch dossiers"),
                ("next-steps", "ns", "next-steps", "Compile offline NEXT_STEPS action rollup"),
            ),
        },
        {
            "name": "security",
            "alias": "sec",
            "desc": "Audit DMARC RUA alignment and graduation readiness",
            "require_project": False,
            "subs": (
                ("dmarc", "dm", "dmarc", "Analyze local or IMAP DMARC RUA reports"),
            ),
        },
    )

    def __init__(
        self,
        default_root: Optional[Path] = None,
        dispatcher_factory: Optional[Callable[[Optional[Path]], Any]] = None,
        input_fn: Optional[Callable[[str], str]] = None,
        out: Optional[TextIO] = None,
        err: Optional[TextIO] = None,
        allow_empty_help: bool = True,
    ) -> None:
        """Bind default workspace root, dispatcher factory, and I/O seams."""
        self.default_root = default_root
        self._dispatcher_factory = dispatcher_factory
        self._input_fn = input_fn
        self._out = out if out is not None else sys.stdout
        self._err = err if err is not None else sys.stderr
        self.allow_empty_help = allow_empty_help

    @classmethod
    def _valueFlags(cls) -> Set[str]:
        """Return all CLI flags that consume a following value token."""
        return set(Parser.FLAGS_TAKING_VALUE) | set(cls.EXTRA_VALUE_FLAGS)

    @classmethod
    def categoryTokens(cls) -> Tuple[str, ...]:
        """Return all canonical category names and short aliases."""
        tokens: List[str] = []
        for cat in cls.CATEGORIES:
            tokens.append(cat["name"])
            if cat["alias"]:
                tokens.append(cat["alias"])
        return tuple(tokens)

    @classmethod
    def resolveCategory(cls, token: str) -> Optional[Dict[str, Any]]:
        """Resolve a category name or alias to its specification dictionary."""
        key = token.strip().lower()
        for cat in cls.CATEGORIES:
            if key == cat["name"] or (cat["alias"] and key == cat["alias"]):
                return cat
        return None

    @classmethod
    def resolveSubcommand(
        cls, category: str, token: str
    ) -> Optional[Dict[str, str]]:
        """Resolve a subcommand name or alias inside a category."""
        cat = cls.resolveCategory(category)
        if cat is None:
            return None
        key = token.strip().lower()
        for name, alias, legacy, desc in cat["subs"]:
            if key in (name, legacy) or (alias and key == alias):
                return {
                    "name": name,
                    "alias": alias,
                    "legacy": legacy,
                    "desc": desc,
                }
        return None

    @classmethod
    def _formatRow(cls, indent: int, label: str, desc: str) -> str:
        """Align a dnd-style help row so descriptions start at column 28."""
        prefix = f"{' ' * indent}{label}"
        pad = max(cls.HELP_COL - len(prefix), 2)
        return f"{prefix}{' ' * pad}{desc}"

    @classmethod
    def _labelPipe(cls, name: str, alias: str) -> str:
        """Join canonical name and optional short alias with a pipe."""
        return f"{name}|{alias}" if alias else name

    @classmethod
    def formatHelp(
        cls, exe_path: str = "mmail", category: Optional[str] = None
    ) -> str:
        """Format canonical dnd-style help for top-level or one category."""
        lines: List[str] = [f"{exe_path} {cls.TAGLINE}"]
        if category == "shell":
            lines.append(
                cls._formatRow(
                    2,
                    "shell|sh",
                    "Interactive REPL shell (optional -p <project>)",
                )
            )
            lines.append("Usage: mmail shell [-p <project>]")
            return "\n".join(lines) + "\n"
        if category is not None:
            cat = cls.resolveCategory(category)
            if cat is not None:
                cat_lbl = cls._labelPipe(cat["name"], cat["alias"])
                lines.append(cls._formatRow(2, cat_lbl, cat["desc"]))
                for name, alias, _legacy, desc in cat["subs"]:
                    lines.append(
                        cls._formatRow(4, cls._labelPipe(name, alias), desc)
                    )
                proj_hint = " -p <project>" if cat["require_project"] else " [-p <project>]"
                lines.append(
                    f"Usage: mmail {cat['name']} <subcommand>{proj_hint} [options]"
                )
                return "\n".join(lines) + "\n"
        lines.append(
            cls._formatRow(
                2, "shell|sh", "Interactive REPL shell (optional -p <project>)"
            )
        )
        for cat in cls.CATEGORIES:
            cat_lbl = cls._labelPipe(cat["name"], cat["alias"])
            lines.append(cls._formatRow(2, cat_lbl, cat["desc"]))
            for name, alias, _legacy, desc in cat["subs"]:
                lines.append(
                    cls._formatRow(4, cls._labelPipe(name, alias), desc)
                )
        return "\n".join(lines) + "\n"

    @classmethod
    def _firstPosIndex(
        cls, argv: Sequence[str], value_flags: Set[str]
    ) -> Optional[int]:
        """Return index of the first positional token while skipping flags."""
        idx = 0
        while idx < len(argv):
            tok = argv[idx]
            if tok == "--":
                return idx + 1 if idx + 1 < len(argv) else None
            if tok.startswith("-"):
                if "=" not in tok and tok in value_flags:
                    idx += 2
                    continue
                idx += 1
                continue
            return idx
        return None

    @classmethod
    def _extractProjectFlag(
        cls, argv: Sequence[str], value_flags: Set[str]
    ) -> Tuple[Optional[str], List[str], Optional[str]]:
        """Extract -p/--project from argv, returning (project, rest, err)."""
        project: Optional[str] = None
        cleaned: List[str] = []
        idx = 0
        while idx < len(argv):
            tok = argv[idx]
            if tok in cls.PROJECT_FLAGS:
                if idx + 1 >= len(argv) or argv[idx + 1].startswith("-"):
                    return None, [], f"Flag '{tok}' requires a project slug."
                val = argv[idx + 1].strip()
                if project is not None and project != val:
                    return (
                        None, [], f"Conflicting projects '{project}' and '{val}'."
                    )
                project = val
                idx += 2
                continue
            if tok.startswith("--project=") or tok.startswith("-p="):
                val = tok.split("=", 1)[1].strip()
                if not val or val.startswith("-"):
                    return None, [], f"Flag '{tok}' requires a project slug."
                if project is not None and project != val:
                    return (
                        None, [], f"Conflicting projects '{project}' and '{val}'."
                    )
                project = val
                idx += 1
                continue
            cleaned.append(tok)
            if tok.startswith("-") and "=" not in tok and tok in value_flags:
                if idx + 1 < len(argv):
                    cleaned.append(argv[idx + 1])
                    idx += 2
                    continue
            idx += 1
        return project, cleaned, None

    @classmethod
    def _missingProjectError(
        cls, raw_argv: Sequence[str], default_root: Optional[Path],
        cat_name: str, sub_name: str,
    ) -> str:
        """Build actionable error message listing discovered RFQ projects."""
        root = Parser.extractRoot(raw_argv, default_root=default_root)
        discovered = core.Paths.discoverProjects(root)
        proj_str = ", ".join(discovered) if discovered else "(none found)"
        example = discovered[0] if discovered else "<project>"
        return (
            f"Missing required -p/--project for 'mmail {cat_name} {sub_name}'.\n"
            f"  Discovered RFQ projects : {proj_str}\n"
            f"  Example                 : mmail {cat_name} {sub_name} -p {example}"
        )

    @classmethod
    def _translateShell(
        cls, raw_argv: Sequence[str], value_flags: Set[str]
    ) -> Dict[str, Any]:
        """Translate shell|sh arguments into a REPL launch route."""
        if any(tok in cls.HELP_FLAGS for tok in raw_argv):
            return {"action": "help", "category": "shell"}
        proj, rest, err = cls._extractProjectFlag(raw_argv, value_flags)
        if err:
            return {"action": "error", "code": 2, "message": err}
        extras = [t for t in rest[1:] if not t.startswith("-")]
        if extras:
            return {
                "action": "error",
                "code": 2,
                "message": f"Unexpected shell argument(s): {' '.join(extras)}",
            }
        return {"action": "shell", "project": proj}

    @classmethod
    def _translateCategory(
        cls,
        raw_argv: Sequence[str],
        cat_spec: Dict[str, Any],
        default_root: Optional[Path],
        value_flags: Set[str],
    ) -> Dict[str, Any]:
        """Translate a categorized command into Dispatcher argv."""
        cat_name = cat_spec["name"]
        proj, stripped, err = cls._extractProjectFlag(raw_argv, value_flags)
        if err:
            return {"action": "error", "code": 2, "message": err}
        cat_idx = cls._firstPosIndex(stripped, value_flags)
        if cat_idx is None:
            return {"action": "help", "category": cat_name}
        pre_flags = stripped[:cat_idx]
        after_cat = stripped[cat_idx + 1:]
        sub_idx = cls._firstPosIndex(after_cat, value_flags)
        if sub_idx is None:
            if not after_cat or any(t in cls.HELP_FLAGS for t in stripped):
                return {"action": "help", "category": cat_name}
            return {
                "action": "error",
                "code": 2,
                "message": f"Missing subcommand for category '{cat_name}'.",
            }
        sub_tok = after_cat[sub_idx]
        sub_spec = cls.resolveSubcommand(cat_name, sub_tok)
        if sub_spec is None:
            return {
                "action": "error",
                "code": 2,
                "message": (
                    f"Unknown subcommand '{sub_tok}' in category '{cat_name}'."
                ),
            }
        rest_tokens = after_cat[:sub_idx] + after_cat[sub_idx + 1:]
        has_help = any(t in cls.HELP_FLAGS for t in pre_flags + rest_tokens)
        legacy = sub_spec["legacy"]
        if has_help:
            if proj is not None:
                argv = [*pre_flags, proj, legacy, *rest_tokens]
            elif cat_spec["require_project"]:
                argv = [*pre_flags, "_help", legacy, *rest_tokens]
            else:
                argv = [*pre_flags, legacy, *rest_tokens]
            return {"action": "dispatch", "argv": argv, "legacy": False}
        if cat_spec["require_project"] and proj is None:
            msg = cls._missingProjectError(
                raw_argv, default_root, cat_name, sub_spec["name"]
            )
            return {"action": "error", "code": 2, "message": msg}
        argv = (
            [*pre_flags, proj, legacy, *rest_tokens]
            if proj is not None
            else [*pre_flags, legacy, *rest_tokens]
        )
        return {
            "action": "dispatch",
            "argv": argv,
            "category": cat_name,
            "subcommand": sub_spec["name"],
            "project": proj,
            "legacy": False,
        }

    @classmethod
    def translateArgs(
        cls,
        raw_argv: Sequence[str],
        default_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Classify raw CLI argv into help, shell, categorized, or legacy."""
        argv = list(raw_argv)
        if not argv:
            return {"action": "empty"}
        value_flags = cls._valueFlags()
        first_idx = cls._firstPosIndex(argv, value_flags)
        if first_idx is None:
            if any(tok in cls.HELP_FLAGS for tok in argv):
                return {"action": "help", "category": None}
            return {"action": "dispatch", "argv": argv, "legacy": True}
        first_tok = argv[first_idx]
        low = first_tok.lower()
        if low in cls.HELP_TOKENS:
            return {"action": "help", "category": None}
        if low in cls.SHELL_TOKENS:
            return cls._translateShell(argv, value_flags)
        cat_spec = cls.resolveCategory(first_tok)
        if cat_spec is not None:
            return cls._translateCategory(argv, cat_spec, default_root, value_flags)
        return {"action": "dispatch", "argv": argv, "legacy": True}

    def _invokeDispatcher(self, argv: List[str]) -> int:
        """Run Dispatcher in-process and convert SystemExit to an int code."""
        dispatcher = (
            self._dispatcher_factory(self.default_root)
            if self._dispatcher_factory is not None
            else Dispatcher(default_root=self.default_root)
        )
        try:
            dispatcher.run(argv)
            return 0
        except SystemExit as exc:
            if exc.code is None:
                return 0
            if isinstance(exc.code, int):
                return exc.code
            self._err.write(f"{exc.code}\n")
            return 1

    def run(
        self,
        raw_argv: Optional[Sequence[str]] = None,
        exe_path: Optional[str] = None,
    ) -> int:
        """Execute categorized mmail CLI, dnd help, REPL, or legacy dispatch."""
        argv = list(sys.argv[1:] if raw_argv is None else raw_argv)
        resolved_exe = exe_path or str(Path(sys.argv[0]).resolve())
        plan = self.translateArgs(argv, default_root=self.default_root)
        action = plan["action"]
        if action == "empty":
            if self.allow_empty_help:
                self._out.write(self.formatHelp(exe_path=resolved_exe))
                return 0
            return self._invokeDispatcher([])
        if action == "help":
            self._out.write(
                self.formatHelp(
                    exe_path=resolved_exe, category=plan.get("category")
                )
            )
            return 0
        if action == "error":
            self._err.write(f"ERROR: {plan['message']}\n")
            return int(plan.get("code", 2))
        if action == "shell":
            repl = ShellRepl(
                dispatch_fn=lambda line_argv: self.run(
                    line_argv, exe_path=resolved_exe
                ),
                active_project=plan.get("project"),
                input_fn=self._input_fn,
                out=self._out,
                err=self._err,
                category_tokens=self.categoryTokens(),
            )
            return repl.run()
        return self._invokeDispatcher(plan["argv"])
