"""Unit tests for mxy.mail.message.EpisodePartitioner Mode 1 and Mode 2."""

import unittest

from mxy.mail import message  # EpisodePartitioner, SidecarWriter


class TestEpisodePartitioner(unittest.TestCase):
    """Verify Mode-1 multi-channel merging, 180KB shards, and Mode-2 splits."""

    def test_normalizeSubject(self) -> None:
        """Verify subject prefix stripping, handle extraction, and refs."""
        cls = message.EpisodePartitioner
        self.assertEqual(
            cls.normalizeSubject("Re: Fwd: [EXTERNAL] Re[2]:  Gas CHP  Quote "),
            "gas chp quote",
        )
        refs = cls.parseRefs("<r1@a.com> <r2@a.com> <r1@a.com>")
        self.assertEqual(refs, ["<r1@a.com>", "<r2@a.com>"])

        handles = cls.extractHandles(
            {
                "from": "Wade Holst <Wade@Hq.Example.com>",
                "to": "Estimator <Rep@Finning.com>",
                "cc": "Ops <ops@hq.example.com>",
                "sender_handle": "@finning_bot",
            }
        )
        self.assertEqual(
            handles,
            {"wade@hq.example.com", "rep@finning.com", "ops@hq.example.com", "@finning_bot"},
        )

    def test_filterInbox(self) -> None:
        """Verify deterministic pre-filtering of newsletters, 2FA, and ICS."""
        cls = message.EpisodePartitioner
        msgs = [
            {
                "message_id": "<newsletter@news.test>",
                "from": "digest@news.test",
                "subject": "Weekly Power Digest",
                "headers": {"List-Unsubscribe": "<mailto:unsub@news.test>"},
            },
            {
                "message_id": "<cal@google.com>",
                "from": "calendar-notification@google.com",
                "subject": "Invitation: CHP Design Sync @ Wed",
                "attachments": [{"filename": "invite.ics"}],
            },
            {
                "message_id": "<otp@auth.test>",
                "from": "security@auth.test",
                "subject": "Your verification code is 448921",
                "delta_body": "Use verification code 448921 to sign in.",
            },
            {
                "message_id": "<rcpt@stripe.test>",
                "from": "receipts@stripe.test",
                "subject": "Your receipt from Acme Cloud #9921",
                "delta_body": "Paid 49.00 USD.",
            },
            {
                "message_id": "<auto@ticket.test>",
                "from": "noreply@ticket.test",
                "subject": "Support Case #12",
                "headers": {"Auto-Submitted": "auto-replied"},
                "delta_body": "Do not reply to this message.",
            },
            {
                "message_id": "<rfq_tagged@vendor.test>",
                "from": "sales@vendor.test",
                "subject": "Re: Gas CHP Quote",
                "x_rfq_key": "01_CHP__Vendor",
                "headers": {"List-Id": "<sales-team.vendor.test>"},
                "delta_body": "Attached is our budgetary quote.",
            },
            {
                "message_id": "<human@partner.test>",
                "from": "pat@partner.test",
                "to": "wade@hq.example.com",
                "subject": "Alberta interconnect timing",
                "delta_body": "Let us review the AESO queue milestones.",
            },
        ]
        kept, dropped = cls.filterInbox(msgs)
        self.assertEqual(len(kept), 2)
        self.assertEqual(
            [m["message_id"] for m in kept],
            ["<rfq_tagged@vendor.test>", "<human@partner.test>"],
        )
        reasons = {m["message_id"]: m["filter_reason"] for m in dropped}
        self.assertEqual(reasons["<newsletter@news.test>"], "list_unsubscribe")
        self.assertEqual(reasons["<cal@google.com>"], "calendar_invite")
        self.assertEqual(reasons["<otp@auth.test>"], "two_factor_auth")
        self.assertEqual(reasons["<rcpt@stripe.test>"], "receipt")
        self.assertEqual(reasons["<auto@ticket.test>"], "noreply_auto")

    def test_mergeMode1(self) -> None:
        """Verify Mode 1 merges channels per rfq_key and rotates >180KB."""
        part = message.EpisodePartitioner()
        self.assertGreater(
            part.estimateBytes(
                {
                    "delta_body": "hi",
                    "attachments": [{"extracted_text": "A" * (message.SidecarWriter.INLINE_MAX_BYTES + 10)}],
                }
            ),
            part.NODE_HEADER_OVERHEAD,
        )
        res = part.mergeMode1(
            project_slug="hcip",
            rfq_key="01_CHP__Finning",
            emails=[
                {
                    "message_id": "<m2@finning.com>",
                    "gm_thrid": "thrid_b",
                    "timestamp": 200.0,
                    "delta_body": "Vendor reply",
                },
                {
                    "message_id": "<foreign@hays75.ca>",
                    "x_wmc_project": "hays75",
                    "gm_thrid": "thrid_foreign",
                    "timestamp": 50.0,
                    "delta_body": "Wrong project",
                },
                {
                    "message_id": "<m1@hq.example.com>",
                    "gm_thrid": "thrid_a",
                    "timestamp": 100.0,
                    "delta_body": "Initial RFQ",
                },
            ],
            call_logs=[
                {
                    "filename": "log_20261207.md",
                    "timestamp": 150.0,
                    "text": "Spoke with estimator.",
                }
            ],
            metacomm_msgs=[
                {
                    "external_id": "tg-99",
                    "timestamp": 250.0,
                    "body": "Telegram ping confirmed.",
                }
            ],
            audiox_meetings=[
                {
                    "meeting_id": "mtg-01",
                    "timestamp": 300.0,
                    "transcript_rel_path": "hcip/data/audio/m1/transcript.md",
                }
            ],
        )
        self.assertEqual(res["gmail_thread_ids"], ["thrid_a", "thrid_b"])
        self.assertFalse(res["rotated"])
        self.assertEqual(len(res["shards"]), 1)
        self.assertEqual(res["shards"][0]["filename"], "transcript.md")
        self.assertEqual(
            [n["channel_kind"] for n in res["nodes"]],
            [
                "EMAIL",
                "CALL_LOG",
                "EMAIL",
                "METACOMM_MSG",
                "AUDIOX_MEETING",
            ],
        )

        chunk = "X" * 15000
        heavy_emails = [
            {
                "message_id": f"<heavy-{idx}@finning.com>",
                "gm_thrid": "thrid_heavy",
                "timestamp": float(idx * 100),
                "delta_body": chunk,
            }
            for idx in range(1, 16)
        ]
        rotated = part.mergeMode1("hcip", "01_CHP__Finning", emails=heavy_emails)
        self.assertTrue(rotated["rotated"])
        self.assertEqual(len(rotated["shards"]), 2)
        self.assertEqual(
            rotated["shards"][0]["filename"], "transcript_epoch_001.md"
        )
        self.assertFalse(rotated["shards"][0]["is_active"])
        self.assertEqual(rotated["shards"][1]["filename"], "transcript.md")
        self.assertTrue(rotated["shards"][1]["is_active"])
        self.assertEqual(
            sum(len(s["nodes"]) for s in rotated["shards"]), 15
        )

    def test_buildRefComponents(self) -> None:
        """Verify siblings sharing an uncached parent Message-ID union."""
        comps = message.EpisodePartitioner.buildRefComponents(
            [
                {
                    "message_id": "<c2@ex.com>",
                    "references": "<missing_root@ex.com>",
                    "timestamp": 200.0,
                },
                {
                    "message_id": "<unrelated@ex.com>",
                    "timestamp": 150.0,
                },
                {
                    "message_id": "<c1@ex.com>",
                    "in_reply_to": "<missing_root@ex.com>",
                    "timestamp": 100.0,
                },
            ]
        )
        self.assertEqual(len(comps), 2)
        self.assertEqual(
            [m["message_id"] for m in comps[0]],
            ["<c1@ex.com>", "<c2@ex.com>"],
        )
        self.assertEqual(comps[1][0]["message_id"], "<unrelated@ex.com>")

    def test_splitMode2_dormancy(self) -> None:
        """Verify >=30-45d dormancy splits only when subject or party shifts."""
        day = 86400.0
        part = message.EpisodePartitioner(dormancy_days=30.0)
        msgs = [
            {
                "message_id": "<m1@ex.com>",
                "from": "wade@hq.example.com",
                "to": "alice@ex.com",
                "subject": "Q1 Scope Review",
                "timestamp": 1 * day,
            },
            {
                "message_id": "<m2@ex.com>",
                "in_reply_to": "<m1@ex.com>",
                "from": "alice@ex.com",
                "to": "wade@hq.example.com",
                "subject": "Re: Q1 Scope Review",
                "timestamp": 50 * day,
            },
            {
                "message_id": "<m3@ex.com>",
                "in_reply_to": "<m2@ex.com>",
                "from": "alice@ex.com",
                "to": "wade@hq.example.com",
                "subject": "Re: Q3 Expansion Contract",
                "timestamp": 53 * day,
            },
            {
                "message_id": "<m4@ex.com>",
                "in_reply_to": "<m3@ex.com>",
                "from": "alice@ex.com",
                "to": "wade@hq.example.com",
                "subject": "Q4 Commercial Term Sheet",
                "timestamp": 90 * day,
            },
            {
                "message_id": "<m5@ex.com>",
                "in_reply_to": "<m4@ex.com>",
                "from": "alice@ex.com",
                "to": "wade@hq.example.com",
                "cc": "counsel@ex.com",
                "subject": "Re: Q4 Commercial Term Sheet",
                "timestamp": 136 * day,
            },
        ]
        res = part.splitMode2(msgs)
        eps = res["episodes"]
        self.assertEqual(len(eps), 3)
        self.assertEqual(
            [m["message_id"] for m in eps[0]["messages"]],
            ["<m1@ex.com>", "<m2@ex.com>", "<m3@ex.com>"],
        )
        self.assertEqual(eps[0]["split_reason"], "root")
        self.assertEqual(
            [m["message_id"] for m in eps[1]["messages"]], ["<m4@ex.com>"]
        )
        self.assertEqual(eps[1]["split_reason"], "dormancy_subject_shift")
        self.assertEqual(
            [m["message_id"] for m in eps[2]["messages"]], ["<m5@ex.com>"]
        )
        self.assertEqual(eps[2]["split_reason"], "dormancy_participant_shift")

    def test_splitMode2_sizecap(self) -> None:
        """Verify Mode-2 episodes split cleanly when exceeding ~180 KB."""
        part = message.EpisodePartitioner(epoch_max_bytes=20000)
        chunk = "Z" * 12000
        msgs = [
            {
                "message_id": "<s1@ex.com>",
                "from": "a@ex.com",
                "to": "b@ex.com",
                "subject": "Large Thread",
                "timestamp": 100.0,
                "delta_body": chunk,
            },
            {
                "message_id": "<s2@ex.com>",
                "in_reply_to": "<s1@ex.com>",
                "from": "b@ex.com",
                "to": "a@ex.com",
                "subject": "Re: Large Thread",
                "timestamp": 200.0,
                "delta_body": chunk,
            },
        ]
        res = part.splitMode2(msgs)
        self.assertEqual(len(res["episodes"]), 2)
        self.assertEqual(res["episodes"][1]["split_reason"], "epoch_size_cap")
        self.assertTrue(
            res["episodes"][0]["episode_id"].startswith("ep_001_01_")
        )


if __name__ == "__main__":
    unittest.main()
