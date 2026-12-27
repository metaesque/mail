"""Unit tests for mxy.mail.core.Paths workspace and campaign path resolution."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths


class TestPaths(unittest.TestCase):
    """Verify core.Paths directory anchors, manifest discovery, and self-heal."""

    def test_discoverProjects(self) -> None:
        """Verify discoverProjects, ensureDirs, missingFiles, and repo depth."""
        repo_paths = core.Paths(domain_project="hcip")
        self.assertTrue(
            (repo_paths.repoPromptsDir.parent.parent / "mail").is_dir()
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="demo")
            paths.ensureDirs()
            self.assertEqual(len(paths.missingFiles()), 3)

            paths.configPath.write_text(
                json.dumps({"project_slug": "demo"}), encoding="utf-8"
            )
            paths.templatePath.write_text(
                "Dear {greeting},\n", encoding="utf-8"
            )
            paths.vendorsJsonPath.write_text("[]", encoding="utf-8")
            self.assertEqual(paths.missingFiles(), [])
            self.assertEqual(core.Paths.discoverProjects(root), ["demo"])

    def test_shardPath(self) -> None:
        """Verify contact shard validation and sorted shard discovery."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="demo")
            paths.contactsDir.mkdir(parents=True, exist_ok=True)
            advisor_p = paths.shardPath("advisors")
            self.assertEqual(advisor_p.name, "advisor.json")
            advisor_p.write_text("[]", encoding="utf-8")
            (paths.contactsDir / "advisor.json.bak").write_text(
                "[]", encoding="utf-8"
            )
            self.assertEqual(paths.discoverShards(), [advisor_p])

    def test_manifestNotes(self) -> None:
        """Verify read-only project manifest notes and spec collection paths."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="demo")
            paths.ensureDirs()
            note_p = root / "demo" / "data" / "note_a.md"
            note_p.write_text("# Note\n", encoding="utf-8")
            bom_p = root / "demo" / "data" / "bom.json"
            bom_p.write_text("{}", encoding="utf-8")
            manifest_p = root / "demo" / "data" / "demo_manifest.json"
            manifest_p.write_text(
                json.dumps(
                    {
                        "schema_version": "2.0",
                        "site_cad": {
                            "compiled_outputs": ["demo/data/bom.json"]
                        },
                        "collections": {
                            "notes": {
                                "items": [
                                    {
                                        "id": "n1",
                                        "path": "demo/data/note_a.md",
                                        "summary": "Overview",
                                    }
                                ]
                            },
                            "finance": {"source_json": "demo/data/bom.json"},
                        },
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(paths.manifestPath, manifest_p)
            notes = paths.manifestNotes()
            specs = paths.manifestSpecs()
            self.assertEqual(len(notes), 1)
            self.assertTrue(notes[0]["exists"])
            self.assertEqual(len(specs), 2)

    def test_resolveAttachment(self) -> None:
        """Verify draft path resolution, formatRel, and attachment self-healing."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            self.assertEqual(paths.resolveDraftFile(), paths.draftOutputPath)
            custom_p = paths.resolveDraftFile("custom_draft.json")
            self.assertEqual(
                paths.formatRel(custom_p), "hcip/data/mail/custom_draft.json"
            )

            uid_dir = paths.sharedAttsDir / "901"
            uid_dir.mkdir(parents=True, exist_ok=True)
            pdf_p = uid_dir / "quote.pdf"
            pdf_p.write_bytes(b"%PDF-1.4")
            att = {
                "filename": "quote.pdf",
                "path": str(
                    root
                    / "hcip"
                    / "data"
/ "mail"
                    / "vendor_threads"
                    / "_uid_attachments"
                    / "901"
                    / "quote.pdf"
                ),
            }
            healed = paths.resolveAttachment(att, "901")
            self.assertEqual(healed, pdf_p)
            self.assertEqual(att["path"], str(pdf_p))

    def test_transcriptPath(self) -> None:
        """Verify 5-file vendor_threads sibling paths, aliases, and key guards."""
        self.assertEqual(
            core.Paths.SIBLING_FILENAMES,
            (
                "transcript.md",
                "analysis.md",
                "summary.md",
                "details.md",
                "conversation.md",
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            key = "01_CHP__Finning"
            v_dir = root / "hcip" / "data" / "mail" / "vendor_threads" / key

            self.assertEqual(paths.transcriptPath(key), v_dir / "transcript.md")
            self.assertEqual(paths.transcript_path(key), v_dir / "transcript.md")
            self.assertEqual(paths.threadPath(key), v_dir / "thread.md")
            self.assertEqual(paths.thread_path(key), v_dir / "thread.md")
            self.assertEqual(paths.analysisPath(key), v_dir / "analysis.md")
            self.assertEqual(paths.analysis_path(key), v_dir / "analysis.md")
            self.assertEqual(paths.summaryMdPath(key), v_dir / "summary.md")
            self.assertEqual(paths.summary_md_path(key), v_dir / "summary.md")
            self.assertEqual(paths.summaryPath(key), v_dir / "summary.md")
            self.assertEqual(paths.summary_path(key), v_dir / "summary.md")
            self.assertEqual(paths.detailsPath(key), v_dir / "details.md")
            self.assertEqual(paths.details_path(key), v_dir / "details.md")
            self.assertEqual(
                paths.conversationPath(key), v_dir / "conversation.md"
            )
            self.assertEqual(
                paths.conversation_path(key), v_dir / "conversation.md"
            )
            self.assertEqual(paths.contextPath(key), v_dir / "context.md")
            self.assertEqual(paths.context_path(key), v_dir / "context.md")
            self.assertEqual(paths.attachmentsDir(key), v_dir / "attachments")
            self.assertEqual(paths.attachments_dir(key), v_dir / "attachments")

            for sib in core.Paths.SIBLING_FILENAMES:
                self.assertEqual(paths.siblingPath(key, sib), v_dir / sib)
                self.assertEqual(paths.sibling_path(key, sib), v_dir / sib)

            with self.assertRaises(ValueError):
                paths.siblingPath(key, "thread.md")
            for bad_key in ("", "  ", "..", "../escape", "a/b", "a\\b"):
                with self.assertRaises(ValueError):
                    paths.transcriptPath(bad_key)
                with self.assertRaises(ValueError):
                    paths.analysisPath(bad_key)
                with self.assertRaises(ValueError):
                    paths.detailsPath(bad_key)
                with self.assertRaises(ValueError):
                    paths.conversationPath(bad_key)
                with self.assertRaises(ValueError):
                    paths.contextPath(bad_key)

    def test_nextStepsMdPath(self) -> None:
        """Verify NEXT_STEPS.md and next_steps.json paths and aliases."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            rfq_dir = root / "hcip" / "data" / "mail"
            self.assertEqual(paths.nextStepsMdPath, rfq_dir / "NEXT_STEPS.md")
            self.assertEqual(
                paths.next_steps_md_path, rfq_dir / "NEXT_STEPS.md"
            )
            self.assertEqual(
                paths.nextStepsJsonPath, rfq_dir / "next_steps.json"
            )
            self.assertEqual(
                paths.next_steps_json_path, rfq_dir / "next_steps.json"
            )

    def test_watchlistPath(self) -> None:
        """Verify watchlistPath property and snake_case alias resolution."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            expected = root / "hcip" / "data" / "mail" / "watchlist.json"
            self.assertEqual(paths.watchlistPath, expected)
            self.assertEqual(paths.watchlist_path, expected)


if __name__ == "__main__":
    unittest.main()
