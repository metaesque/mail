"""Unit tests for mxy.mail.cli.WatchCommand offline watchlist CLI verbs."""

import argparse
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from mxy.mail import cli  # WatchCommand
from mxy.mail import core  # Paths, ProjectConfig, StateStore


class TestWatchCommand(unittest.TestCase):
    """Verify WatchCommand flag sync, subparser, and add/list/remove/suggest."""

    @staticmethod
    def _seed(root: Path, wl_cfg: dict = None) -> tuple:
        """Create isolated campaign Paths, ProjectConfig, and StateStore."""
        paths = core.Paths(projects_root=root, domain_project="demo")
        paths.ensureDirs()
        raw_cfg = {
            "project_slug": "demo",
            "gmail_user": "wade@hq.example.com",
            "gmail_label": "DEMO-RFQ",
        }
        if wl_cfg:
            raw_cfg["watchlist"] = wl_cfg
        paths.configPath.write_text(json.dumps(raw_cfg), encoding="utf-8")
        cfg = core.ProjectConfig.loadStrict(paths.configPath, domain_project="demo")
        return paths, cfg, core.StateStore(paths, config=cfg)

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_syncCliFlags(self) -> None:
        """Verify syncCliFlags registers watch subcommand and value flags."""
        flags = set()
        subs = cli.WatchCommand.syncCliFlags(("status",), flags)
        self.assertTrue("watch" in subs)
        for flag in ("--domain", "--subject", "--message-id", "--label", "--id"):
            self.assertTrue(flag in flags)

    def test_registerCli(self) -> None:
        """Verify registerCli attaches watch subparser without backticks."""
        parser = argparse.ArgumentParser(prog="rfq")
        sub = parser.add_subparsers(dest="subcommand", required=True)
        cli.WatchCommand.registerCli(
            sub, lambda: argparse.ArgumentParser(add_help=False),
            argparse.RawDescriptionHelpFormatter,
        )
        ns = parser.parse_args(
            ["watch", "add", "--domain", "finning.com", "--target", "01_CHP"]
        )
        self.assertEqual(ns.watch_action, "add")
        self.assertEqual(ns.domain, "finning.com")
        self.assertEqual(ns.target, "01_CHP")
        help_txt = parser.format_help()
        self.assertTrue("\x60" not in help_txt, "Unexpected backtick in help")

    def test_formatRules(self) -> None:
        """Verify formatRules renders empty and populated lists cleanly."""
        empty_txt = cli.WatchCommand.formatRules([], project_slug="demo")
        self._assertHas("(none configured)", empty_txt)
        filled = cli.WatchCommand.formatRules(
            [{"id": "wl_1", "source": "watchlist", "domain": "cat.com", "target_key": "k1"}],
            project_slug="demo",
        )
        self._assertHas("[wl_1] (watchlist) target=k1 | domain=cat.com", filled)
        self.assertTrue("\x60" not in filled, "Unexpected backtick in output")

    def test_dispatchCli_add(self) -> None:
        """Verify watch add persists valid rules and blocks freemail wildcards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store = self._seed(root)
            add_ns = argparse.Namespace(
                watch_action="add", email="", domain="finning.com", subject="",
                message_id="", label="", target="01_CHP", note="Main vendor",
                watch_id="", watch_json=False, watch_apply=False, limit=None,
            )
            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                rule = cli.WatchCommand.dispatchCli(
                    add_ns, paths, cfg, store, [], {}, {}
                )
            self.assertEqual(rule["domain"], "finning.com")
            self._assertHas("Output: demo/data/mail/watchlist.json", out_buf.getvalue())

            bad_ns = argparse.Namespace(
                watch_action="add", email="", domain="gmail.com", subject="",
                message_id="", label="", target="", note="", watch_id="",
                watch_json=False, watch_apply=False, limit=None,
            )
            err_buf = io.StringIO()
            with mock.patch("sys.stderr", err_buf):
                with self.assertRaises(SystemExit) as ctx:
                    cli.WatchCommand.dispatchCli(
                        bad_ns, paths, cfg, store, [], {}, {}
                    )
            self.assertEqual(ctx.exception.code, 2)
            self._assertHas("Blocked freemail domain wildcard", err_buf.getvalue())

    def test_dispatchCli_remove(self) -> None:
        """Verify watch list JSON, mutable remove, and config-rule guard."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store = self._seed(root, wl_cfg={"domains": ["locked.ca"]})
            add_ns = argparse.Namespace(
                watch_action="add", email="rep@gmail.com", domain="", subject="",
                message_id="", label="", target="", note="", watch_id="wl_keep",
                watch_json=False, watch_apply=False, limit=None,
            )
            with mock.patch("sys.stdout", io.StringIO()):
                cli.WatchCommand.dispatchCli(add_ns, paths, cfg, store, [], {}, {})

            list_ns = argparse.Namespace(
                watch_action="list", watch_json=True, limit=None
            )
            list_buf = io.StringIO()
            with mock.patch("sys.stdout", list_buf):
                cli.WatchCommand.dispatchCli(list_ns, paths, cfg, store, [], {}, {})
            listed = json.loads(list_buf.getvalue())
            self.assertEqual(len(listed), 2)

            rm_ns = argparse.Namespace(
                watch_action="remove", watch_id="wl_keep", email="", domain="",
                subject="", message_id="", label="",
            )
            rm_buf = io.StringIO()
            with mock.patch("sys.stdout", rm_buf):
                removed = cli.WatchCommand.dispatchCli(
                    rm_ns, paths, cfg, store, [], {}, {}
                )
            self.assertEqual(len(removed), 1)
            self._assertHas("Removed 1 rule(s)", rm_buf.getvalue())

            rm_cfg = argparse.Namespace(
                watch_action="remove", watch_id="", email="", domain="locked.ca",
                subject="", message_id="", label="",
            )
            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    cli.WatchCommand.dispatchCli(
                        rm_cfg, paths, cfg, store, [], {}, {}
                    )
            self.assertEqual(ctx.exception.code, 2)

    def test_dispatchCli_suggest(self) -> None:
        """Verify watch suggest proposes rules offline and --apply persists them."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store = self._seed(root)
            recs = [{"rfq_key": "01_CHP__Cat", "emails": ["sales@cat.com"]}]
            sug_ns = argparse.Namespace(
                watch_action="suggest", limit=5, watch_json=False, watch_apply=True
            )
            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                props = cli.WatchCommand.dispatchCli(
                    sug_ns, paths, cfg, store, recs, {}, {}
                )
            self.assertGreaterEqual(len(props), 2)
            self._assertHas("Applied", out_buf.getvalue())
            self.assertTrue(paths.watchlistPath.is_file())


if __name__ == "__main__":
    unittest.main()
