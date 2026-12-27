"""Offline unit tests for mxy.mail.core.IdentityPolicy."""

from types import SimpleNamespace
import unittest

from mxy.mail import core  # IdentityPolicy


class TestIdentityPolicy(unittest.TestCase):
    """Verify first-party Workspace identity matching and court ownership."""

    def test_fromConfig_defaults(self) -> None:
        """Verify default first-party domains and Workspace group addresses."""
        policy = core.IdentityPolicy.fromConfig()
        self.assertEqual(
            policy.allDomains(),
            ("haysinnovation.ca", "hq.example.com", "metaxy.org"),
        )
        expected_addrs = (
            "admin@haysinnovation.ca",
            "wade@haysinnovation.ca",
            "inquiries@haysinnovation.ca",
            "todd@haysinnovation.ca",
            "sherry@haysinnovation.ca",
            "family@haysinnovation.ca",
        )
        for addr in expected_addrs:
            self.assertTrue(
                addr in policy.allAddresses(),
                f"Missing default Workspace address {addr}",
            )
            self.assertTrue(policy.isFirstPartyAddress(addr))
        self.assertIs(policy(), policy)

    def test_fromConfig_custom(self) -> None:
        """Verify custom config merging without promoting freemail domains."""
        cfg = SimpleNamespace(
            gmail_user="ops@gmail.com",
            gmail_cc="team@partner-internal.ca, Archive <arch@hq.example.com>",
            sender_display="Ops <ops@gmail.com>",
            first_party_domains=("sub.custom.ca",),
            first_party_addresses=("desk@custom.org",),
            use_default_first_party=False,
        )
        policy = core.IdentityPolicy.fromConfig(cfg)
        self.assertTrue(policy.isFirstPartyAddress("ops@gmail.com"))
        self.assertFalse(policy.isFirstPartyDomain("gmail.com"))
        self.assertFalse(policy.isFirstPartyAddress("stranger@gmail.com"))
        self.assertTrue(policy.isFirstPartyAddress("team@partner-internal.ca"))
        self.assertTrue(policy.isFirstPartyAddress("anyone@sub.custom.ca"))
        self.assertTrue(policy.isFirstPartyAddress("desk@custom.org"))
        self.assertFalse(policy.isFirstPartyDomain("hq.example.com"))

    def test_extractAddresses(self) -> None:
        """Verify RFC 5322 parsing, deduplication, and sequence handling."""
        addrs = core.IdentityPolicy.extractAddresses(
            [
                "Wade Holst <Wade@HaysInnovation.ca>, inquiries@haysinnovation.ca",
                "wade@haysinnovation.ca",
                "bad-token-no-at",
            ]
        )
        self.assertEqual(
            addrs,
            ["wade@haysinnovation.ca", "inquiries@haysinnovation.ca"],
        )

    def test_isFirstPartyDomain(self) -> None:
        """Verify domain checks across bare hosts and formatted headers."""
        policy = core.IdentityPolicy.fromConfig()
        self.assertTrue(policy.isFirstPartyDomain("HaysInnovation.ca"))
        self.assertTrue(policy.isFirstPartyDomain("Admin <admin@hq.example.com>"))
        self.assertTrue(policy.isFirstPartyDomain("wade@metaxy.org"))
        self.assertFalse(policy.isFirstPartyDomain("rep@finning.com"))
        self.assertFalse(policy.isFirstPartyDomain(""))

    def test_isFirstPartyAddress(self) -> None:
        """Verify address matching across Workspace groups and external mail."""
        policy = core.IdentityPolicy.fromConfig()
        self.assertTrue(
            policy.isFirstPartyAddress("Family <family@haysinnovation.ca>")
        )
        self.assertTrue(policy.isFirstPartyAddress("sherry@haysinnovation.ca"))
        self.assertTrue(policy.isFirstPartyAddress("todd@haysinnovation.ca"))
        self.assertTrue(policy.isFirstPartyAddress("wade@metaxy.org"))
        self.assertTrue(policy.isFirstPartyAddress("wade@hq.example.com"))
        self.assertFalse(policy.isFirstPartyAddress("sales@vendor.com"))
        self.assertFalse(policy.isFirstPartyAddress("not-an-email"))

    def test_isFirstPartySender(self) -> None:
        """Verify sender checks accept both raw From strings and msg dicts."""
        policy = core.IdentityPolicy.fromConfig()
        self.assertTrue(
            policy.isFirstPartySender(
                {"from": "Inquiries <inquiries@haysinnovation.ca>"}
            )
        )
        self.assertTrue(
            policy.isFirstPartySender({"from_addrs": ["admin@metaxy.org"]})
        )
        self.assertFalse(
            policy.isFirstPartySender({"from": "Estimator <est@vendor.com>"})
        )

    def test_filterExternalAddrs(self) -> None:
        """Verify first-party addresses and groups strip from recipient lists."""
        policy = core.IdentityPolicy.fromConfig()
        raw = (
            "Estimator <est@vendor.com>, "
            "family@haysinnovation.ca, "
            "todd@haysinnovation.ca, "
            "wade@metaxy.org, "
            "wade@hq.example.com, "
            "sales@vendor.com"
        )
        self.assertEqual(
            policy.filterExternalAddrs(raw),
            ["est@vendor.com", "sales@vendor.com"],
        )

    def test_classifyDirection_outbound(self) -> None:
        """Verify Workspace and metaxy senders classify as WADE_OUTBOUND."""
        policy = core.IdentityPolicy.fromConfig()
        for sender in (
            "admin@haysinnovation.ca",
            "wade@haysinnovation.ca",
            "inquiries@haysinnovation.ca",
            "todd@haysinnovation.ca",
            "sherry@haysinnovation.ca",
            "family@haysinnovation.ca",
            "wade@hq.example.com",
            "wade@metaxy.org",
        ):
            stale_msg = {"from": sender, "direction": "VENDOR_INBOUND"}
            self.assertEqual(
                policy.classifyDirection(stale_msg),
                "WADE_OUTBOUND",
                f"Expected WADE_OUTBOUND for {sender}",
            )

    def test_classifyDirection_inbound(self) -> None:
        """Verify vendor mail, noise preservation, and empty-From fallback."""
        policy = core.IdentityPolicy.fromConfig()
        inbound = {
            "from": "rep@vendor.com",
            "to": "inquiries@haysinnovation.ca",
            "cc": "family@haysinnovation.ca, wade@hq.example.com",
        }
        self.assertEqual(policy.classifyDirection(inbound), "VENDOR_INBOUND")
        self.assertEqual(
            policy.classifyDirection(inbound, is_bounce=True), "BOUNCE_DSN"
        )
        self.assertEqual(
            policy.classifyDirection(inbound, is_ooo=True), "VENDOR_OOO"
        )
        self.assertEqual(
            policy.classifyDirection(
                {"message_id": "<m1@hq.example.com>", "direction": "WADE_OUTBOUND"}
            ),
            "WADE_OUTBOUND",
        )

    def test_classifyCourt_ours(self) -> None:
        """Verify vendor reply to Workspace group yields BALL_IN_OUR_COURT."""
        policy = core.IdentityPolicy.fromConfig()
        msgs = [
            {
                "from": "wade@haysinnovation.ca",
                "to": "rep@vendor.com",
                "cc": "todd@haysinnovation.ca",
            },
            {
                "from": "rep@vendor.com",
                "to": "inquiries@haysinnovation.ca",
                "cc": "family@haysinnovation.ca",
            },
        ]
        self.assertEqual(policy.classifyCourt(msgs), "BALL_IN_OUR_COURT")

    def test_classifyCourt_vendor(self) -> None:
        """Verify outbound Workspace follow-up yields AWAITING_VENDOR."""
        policy = core.IdentityPolicy.fromConfig()
        msgs = [
            {"from": "rep@vendor.com", "to": "inquiries@haysinnovation.ca"},
            {
                "from": "sherry@haysinnovation.ca",
                "to": "rep@vendor.com",
                "direction": "VENDOR_INBOUND",
            },
            {"from": "mailer-daemon@googlemail.com", "direction": "BOUNCE_DSN"},
        ]
        self.assertEqual(policy.classifyCourt(msgs), "AWAITING_VENDOR")

    def test_classifyCourt_acked(self) -> None:
        """Verify acked, unsent, and sent-initial fallback court states."""
        policy = core.IdentityPolicy.fromConfig()
        self.assertEqual(
            policy.classifyCourt(
                [{"from": "rep@vendor.com"}], acked=True
            ),
            "COMPLETE_FOR_NOW",
        )
        self.assertEqual(policy.classifyCourt([]), "UNSENT")
        self.assertEqual(
            policy.classifyCourt([], sent_initial=True), "AWAITING_VENDOR"
        )


if __name__ == "__main__":
    unittest.main()
