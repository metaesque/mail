"""First-party domain, Workspace group, and court-turn identity policy."""

from dataclasses import dataclass
from email.utils import getaddresses
from typing import (
    Any,
    ClassVar,
    FrozenSet,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)


@dataclass(frozen=True)
class IdentityPolicy:
    """Identifies first-party addresses/domains and classifies thread turns."""

    DEFAULT_DOMAINS: ClassVar[Tuple[str, ...]] = (
        "hq.example.com",
        "metaxy.org",
        "haysinnovation.ca",
    )

    DEFAULT_WORKSPACE_ADDRESSES: ClassVar[Tuple[str, ...]] = (
        "admin@haysinnovation.ca",
        "wade@haysinnovation.ca",
        "inquiries@haysinnovation.ca",
        "todd@haysinnovation.ca",
        "sherry@haysinnovation.ca",
        "family@haysinnovation.ca",
    )

    NOISE_DIRECTIONS: ClassVar[FrozenSet[str]] = frozenset(
        {"BOUNCE_DSN", "VENDOR_OOO"}
    )
    OUTBOUND_DIRECTIONS: ClassVar[FrozenSet[str]] = frozenset(
        {"WADE_OUTBOUND", "FIRST_PARTY_OUTBOUND"}
    )
    INBOUND_DIRECTIONS: ClassVar[FrozenSet[str]] = frozenset(
        {"VENDOR_INBOUND"}
    )

    COURT_OURS: ClassVar[str] = "BALL_IN_OUR_COURT"
    COURT_VENDOR: ClassVar[str] = "AWAITING_VENDOR"
    COURT_COMPLETE: ClassVar[str] = "COMPLETE_FOR_NOW"
    COURT_UNSENT: ClassVar[str] = "UNSENT"

    domains: FrozenSet[str] = frozenset(DEFAULT_DOMAINS)
    addresses: FrozenSet[str] = frozenset(DEFAULT_WORKSPACE_ADDRESSES)

    @staticmethod
    def _cleanDomain(raw_val: Any) -> str:
        """Normalize a domain or email address to a lowercase bare host."""
        text = str(raw_val or "").strip().lower()
        if not text:
            return ""
        if "<" in text and ">" in text:
            parsed = getaddresses([text])
            if parsed and parsed[0][1]:
                text = parsed[0][1].strip().lower()
        if "@" in text:
            text = text.rsplit("@", 1)[1].strip()
        text = text.lstrip("@.").rstrip(".")
        if not text or " " in text or "." not in text:
            return ""
        return text

    @classmethod
    def extractAddresses(cls, raw_value: Any) -> List[str]:
        """Extract deduplicated lowercase email addresses from headers/seqs."""
        if not raw_value:
            return []
        raw_items: List[str] = []
        if isinstance(raw_value, str):
            raw_items.append(raw_value)
        elif isinstance(raw_value, (list, tuple, set, frozenset)):
            for entry in raw_value:
                if entry is not None and str(entry).strip():
                    raw_items.append(str(entry))
        else:
            text = str(raw_value).strip()
            if text:
                raw_items.append(text)
        out: List[str] = []
        seen: Set[str] = set()
        for _, addr in getaddresses(raw_items):
            clean = str(addr or "").strip().lower()
            if clean and "@" in clean and clean not in seen:
                seen.add(clean)
                out.append(clean)
        return out

    @classmethod
    def fromConfig(
        cls,
        config: Optional[Any] = None,
        extra_domains: Sequence[str] = (),
        extra_addresses: Sequence[str] = (),
        include_defaults: Optional[bool] = None,
    ) -> "IdentityPolicy":
        """Build merged first-party IdentityPolicy from optional config."""
        use_defaults = include_defaults
        if use_defaults is None:
            use_defaults = bool(
                getattr(config, "use_default_first_party", True)
                if config is not None
                else True
            )
        doms: Set[str] = set(cls.DEFAULT_DOMAINS) if use_defaults else set()
        addrs: Set[str] = (
            set(cls.DEFAULT_WORKSPACE_ADDRESSES) if use_defaults else set()
        )
        if config is not None:
            for attr in ("gmail_user", "gmail_cc", "sender_display"):
                addrs.update(cls.extractAddresses(getattr(config, attr, "")))
            for raw_dom in getattr(config, "first_party_domains", ()) or ():
                clean_dom = cls._cleanDomain(raw_dom)
                if clean_dom:
                    doms.add(clean_dom)
            addrs.update(
                cls.extractAddresses(
                    getattr(config, "first_party_addresses", ())
                )
            )
        for raw_dom in extra_domains or ():
            clean_dom = cls._cleanDomain(raw_dom)
            if clean_dom:
                doms.add(clean_dom)
        addrs.update(cls.extractAddresses(extra_addresses))
        return cls(domains=frozenset(doms), addresses=frozenset(addrs))

    def __call__(self) -> "IdentityPolicy":
        """Return self so property and callable access both resolve cleanly."""
        return self

    def allDomains(self) -> Tuple[str, ...]:
        """Return sorted tuple of recognized first-party domains."""
        return tuple(sorted(self.domains))

    def allAddresses(self) -> Tuple[str, ...]:
        """Return sorted tuple of explicit first-party email addresses."""
        return tuple(sorted(self.addresses))

    def isFirstPartyDomain(self, raw_domain_or_addr: Any) -> bool:
        """Return True when bare domain or email address is first-party."""
        dom = self._cleanDomain(raw_domain_or_addr)
        return bool(dom and dom in self.domains)

    def isFirstPartyAddress(self, raw_addr: Any) -> bool:
        """Return True when any parsed address matches first-party rules."""
        addrs = self.extractAddresses(raw_addr)
        if not addrs:
            return False
        for addr in addrs:
            if addr in self.addresses:
                return True
            dom = addr.rsplit("@", 1)[1]
            if dom in self.domains:
                return True
        return False

    def isFirstPartySender(self, from_or_msg: Any) -> bool:
        """Return True when a From header or message dict is first-party."""
        if isinstance(from_or_msg, Mapping):
            raw_from = (
                from_or_msg.get("from")
                or from_or_msg.get("from_addrs")
                or from_or_msg.get("sender")
                or ""
            )
            return self.isFirstPartyAddress(raw_from)
        return self.isFirstPartyAddress(from_or_msg)

    def filterExternalAddrs(self, raw_addrs: Any) -> List[str]:
        """Return deduplicated non-first-party email addresses."""
        return [
            addr
            for addr in self.extractAddresses(raw_addrs)
            if not self.isFirstPartyAddress(addr)
        ]

    def classifyDirection(
        self,
        msg_or_from: Any,
        existing_direction: str = "",
        is_bounce: bool = False,
        is_ooo: bool = False,
    ) -> str:
        """Classify message direction with first-party sender precedence."""
        cur_dir = str(existing_direction or "").strip().upper()
        if isinstance(msg_or_from, Mapping) and not cur_dir:
            cur_dir = str(msg_or_from.get("direction") or "").strip().upper()
        if is_bounce or cur_dir == "BOUNCE_DSN":
            return "BOUNCE_DSN"
        if is_ooo or cur_dir == "VENDOR_OOO":
            return "VENDOR_OOO"
        if isinstance(msg_or_from, Mapping):
            raw_from = (
                msg_or_from.get("from")
                or msg_or_from.get("from_addrs")
                or msg_or_from.get("sender")
                or ""
            )
        else:
            raw_from = msg_or_from
        parsed_from = self.extractAddresses(raw_from)
        if parsed_from:
            if any(self.isFirstPartyAddress(a) for a in parsed_from):
                return "WADE_OUTBOUND"
            return "VENDOR_INBOUND"
        if cur_dir in self.OUTBOUND_DIRECTIONS:
            return "WADE_OUTBOUND"
        if cur_dir in self.INBOUND_DIRECTIONS:
            return "VENDOR_INBOUND"
        return "VENDOR_INBOUND"

    def classifyCourt(
        self,
        messages: Sequence[Mapping[str, Any]],
        acked: bool = False,
        sent_initial: bool = False,
        status_hint: str = "",
    ) -> str:
        """Classify thread ownership as BALL_IN_OUR_COURT or AWAITING_VENDOR."""
        hint = str(status_hint or "").strip().upper()
        if acked or hint == self.COURT_COMPLETE:
            return self.COURT_COMPLETE
        last_dir = ""
        for msg in messages or ():
            if not isinstance(msg, Mapping):
                continue
            kind = str(msg.get("kind") or "").strip().upper()
            raw_dir = str(msg.get("direction") or "").strip().upper()
            if kind == "CALL_LOG" and not raw_dir:
                continue
            direction = self.classifyDirection(msg, existing_direction=raw_dir)
            if direction in self.NOISE_DIRECTIONS:
                continue
            last_dir = direction
        if last_dir == "VENDOR_INBOUND":
            return self.COURT_OURS
        if last_dir == "WADE_OUTBOUND":
            return self.COURT_VENDOR
        if sent_initial or hint in (
            self.COURT_VENDOR,
            "SENT",
            "WAITING_FOR_REPLY",
            "SENT_AWAITING_REPLY",
        ):
            return self.COURT_VENDOR
        if hint in (self.COURT_OURS, "VENDOR_REPLIED_ACTION_NEEDED"):
            return self.COURT_OURS
        return self.COURT_UNSENT
