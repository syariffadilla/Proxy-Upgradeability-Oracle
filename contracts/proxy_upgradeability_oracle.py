# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }

"""Proxy Upgradeability Oracle: can this contract be upgraded by one key?

One contract, any EVM contract on chain 1 or 56. Any account can ask
the contract to check an address; the leader reads the EIP-1967
implementation, admin and beacon slots plus the target and admin
bytecode from pinned public RPCs, every validator independently
re-reads them, and a verdict is written ONLY when they agree exactly
on the compared signal fields. Disagreement means no write (the
transaction goes undetermined). An upgradeability verdict is never
written on one node's word alone.

A check is TWO JSON-RPC batch POSTs. Batch 1 (slots, 3 calls) reads
the three EIP-1967 slots. Batch 2 (codes, 2 calls) reads eth_getCode
of the target and of the admin address from batch 1. Two providers
per chain are pinned because the free tier of the slots provider
(dRPC) caps batches at 3 requests. The verdict is a DETERMINISTIC
rule over the slot values and the admin code (see
verdict_from_signals). No LLM is called anywhere in v1: proxy
detection here is checkable on-chain facts, not an LLM opinion.

Verdicts:
  immutable: no proxy slot is set. The contract is not behind an
      EIP-1967 proxy.
  upgradeable: a proxy slot is set and the admin is a contract or
      unset (UUPS: the upgrade authority lives in the implementation).
  upgradeable_eoa_admin: a proxy slot is set and the admin slot holds
      an address with no code. One key can upgrade the contract.
  unchecked: the target has no code, or a fetch failed. No verdict
      is written for this case.

A verdict is a snapshot of the slots *now*, not a guarantee. A
proxy can be upgraded after the check, and an admin can change.
The submission states this plainly.

What this does NOT detect (honest limits, see README.md): EIP-2535
Diamond proxies and EIP-1167 minimal proxies do not use the EIP-1967
slots, so they read as immutable here. An EIP-7702 delegated EOA
carries code, so it reads as a contract admin. USDC on Ethereum is
NOT an EIP-1967 proxy (its FiatTokenProxy stores the implementation
in slot 0), so it reads as immutable here even though it is
upgradeable through its own proxy pattern.

Target: stable Studionet, GenVM runner py-genlayer v0.2.5
(1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6), same as
SafeLink, Token Safety and the Airdrop Eligibility Oracle. Do NOT
deploy this file to Studio-dev / v0.6 without re-pinning the header.

The pure functions below (normalize_contract_address,
validate_chain_id, rpc_urls, slots_batch_body, codes_batch_body,
extract_address, _parse_batch, derive_signals,
verdict_from_signals) are byte-identical copies of
contracts/proxy_upgradeability_logic.py, which is unit-tested with
plain pytest. They are duplicated here because a single-file GenLayer
contract cannot import a sibling module on-chain.
tests/test_contract_sync.py fails the build if the copies drift.
"""

import json

from genlayer import *

ALLOWED_CHAINS = (1, 56)

# Pinned public RPCs, per chain: (slots provider, codes provider).
# Eth slots: dRPC free tier, batch of 3 verified 25 Nov 2026.
# Eth codes: Blast public API, batch of 2 verified 25 Nov 2026.
# BSC slots: Binance dataseed, batch of 3 verified 25 Nov 2026.
# BSC codes: Binance dataseed1, batch of 2 verified 25 Nov 2026.
RPC_URLS = {
    1: (
        "https://eth.drpc.org",
        "https://eth-mainnet.public.blastapi.io",
    ),
    56: (
        "https://bsc-dataseed.binance.org",
        "https://bsc-dataseed1.binance.org",
    ),
}

IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
ADMIN_SLOT = "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"
BEACON_SLOT = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"

VERDICT_IMMUTABLE = "immutable"
VERDICT_UPGRADEABLE = "upgradeable"
VERDICT_UPGRADEABLE_EOA_ADMIN = "upgradeable_eoa_admin"
VERDICT_UNCHECKED = "unchecked"

ZERO_ADDRESS = "0x" + "0" * 40

# Signal fields the validator must agree on exactly. Everything else
# in the signals dict is observation only. ``parse_ok`` is bound here
# so a leader cannot flip parse_ok to False while keeping all slot/admin
# fields identical and turning an upgradeable result into unchecked.
COMPARED_SIGNAL_KEYS = (
    "chain_id",
    "contract_address",
    "implementation",
    "admin",
    "beacon",
    "admin_is_eoa",
    "status_code",
    "parse_ok",
)

BODY_SAMPLE_LEN = 200

_HEX = "0123456789abcdef"

DEFAULT_TTL_CHECKS = 1000
MAX_LIST_LIMIT = 100


def normalize_contract_address(raw_address):
    """Normalize a contract address into its canonical registry key.

    Lower-case ``0x`` + 40 hex chars. Raises ValueError on anything
    else. The contract converts this to UserError.
    """
    if not isinstance(raw_address, str):
        raise ValueError("contract address must be a string")
    address = raw_address.strip().lower()
    if not address.startswith("0x"):
        raise ValueError("contract address must start with 0x")
    if len(address) != 42:
        raise ValueError("contract address must be 0x + 40 hex chars")
    for ch in address[2:]:
        if ch not in _HEX:
            raise ValueError("contract address contains a non-hex character")
    return address


def validate_chain_id(chain_id):
    """Validate a chain id against the v1 allowlist {1, 56}.

    Returns the chain id unchanged. Raises ValueError on anything
    else (non-int, bool, or a chain outside the allowlist). The
    contract converts this to UserError.
    """
    if isinstance(chain_id, bool) or not isinstance(chain_id, int):
        raise ValueError("chain_id must be an int")
    if chain_id not in ALLOWED_CHAINS:
        raise ValueError("chain_id not supported in v1: " + str(chain_id))
    return chain_id


def rpc_urls(chain_id):
    """Return the (slots_url, codes_url) pair for a chain.

    The chain id must already be validated. Raises ValueError on an
    unknown chain.
    """
    chain_id = validate_chain_id(chain_id)
    return RPC_URLS[chain_id]


def slots_batch_body(contract_address):
    """Build the batch-1 JSON-RPC body: 3 eth_getStorageAt calls.

    Ids 1/2/3 are implementation/admin/beacon, in that order.
    """
    contract_address = normalize_contract_address(contract_address)
    return (
        '[{"jsonrpc":"2.0","id":1,"method":"eth_getStorageAt","params":["'
        + contract_address
        + '","'
        + IMPL_SLOT
        + '","latest"]},'
        + '{"jsonrpc":"2.0","id":2,"method":"eth_getStorageAt","params":["'
        + contract_address
        + '","'
        + ADMIN_SLOT
        + '","latest"]},'
        + '{"jsonrpc":"2.0","id":3,"method":"eth_getStorageAt","params":["'
        + contract_address
        + '","'
        + BEACON_SLOT
        + '","latest"]}]'
    )


def codes_batch_body(contract_address, admin_address):
    """Build the batch-2 JSON-RPC body: 2 eth_getCode calls.

    Id 1 is the target contract, id 2 is the admin address from the
    slots batch (the zero address when the admin slot is empty;
    getCode of the zero address is "0x", which reads as no code).
    """
    contract_address = normalize_contract_address(contract_address)
    admin_address = normalize_contract_address(admin_address)
    return (
        '[{"jsonrpc":"2.0","id":1,"method":"eth_getCode","params":["'
        + contract_address
        + '","latest"]},'
        + '{"jsonrpc":"2.0","id":2,"method":"eth_getCode","params":["'
        + admin_address
        + '","latest"]}]'
    )


def extract_address(word):
    """Extract the address (low 20 bytes) from a 32-byte storage word.

    Returns lower-case "0x" + 40 hex chars, or "" when the word is
    not a 66-char hex string. The zero word yields the zero address.
    """
    if not isinstance(word, str):
        return ""
    word = word.strip().lower()
    if len(word) != 66 or not word.startswith("0x"):
        return ""
    for ch in word[2:]:
        if ch not in _HEX:
            return ""
    return "0x" + word[-40:]


def _parse_batch(body):
    """Parse a JSON-RPC batch response into {id: result}.

    Returns None when the body is not a JSON list, any item is not a
    dict, any item carries an "error", or any result is not a string.
    Batch items may arrive in any order; they are matched by id.
    """
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, list) or len(data) == 0:
        return None
    out = {}
    for item in data:
        if not isinstance(item, dict):
            return None
        if "error" in item:
            return None
        if "result" not in item:
            return None
        result = item["result"]
        if not isinstance(result, str):
            return None
        item_id = item.get("id")
        if item_id is None:
            return None
        out[item_id] = result
    return out


def derive_signals(
    chain_id,
    contract_address,
    slots_url,
    codes_url,
    slots_status,
    slots_body,
    codes_status,
    codes_body,
):
    """Derive the check signals for two fetched JSON-RPC batches.

    ``chain_id`` / ``contract_address`` must already be normalized.
    Runs identically on leader and validator; the validator compares
    exactly the COMPARED_SIGNAL_KEYS fields of the result. A non-200
    status on either batch, an unparseable batch, a batch item error,
    or a target with no code yields ``parse_ok`` False. The contract
    treats that as a failed fetch and writes nothing.
    """
    signals = {
        "chain_id": str(chain_id),
        "contract_address": contract_address,
        "slots_url": slots_url,
        "codes_url": codes_url,
        "status_code": str(slots_status),
        "parse_ok": False,
        "implementation": "",
        "admin": "",
        "beacon": "",
        "admin_is_eoa": "",
        # Observation only: recorded for audit, never compared.
        "target_has_code": "",
        "admin_has_code": "",
        "slots_body_sample": slots_body[:BODY_SAMPLE_LEN],
        "codes_body_sample": codes_body[:BODY_SAMPLE_LEN],
    }
    if slots_status != 200 or codes_status != 200:
        return signals
    slots = _parse_batch(slots_body)
    if slots is None:
        return signals
    codes = _parse_batch(codes_body)
    if codes is None:
        return signals
    impl_word = slots.get(1)
    admin_word = slots.get(2)
    beacon_word = slots.get(3)
    target_code = codes.get(1)
    admin_code = codes.get(2)
    if impl_word is None or admin_word is None or beacon_word is None:
        return signals
    if target_code is None or admin_code is None:
        return signals
    implementation = extract_address(impl_word)
    admin = extract_address(admin_word)
    beacon = extract_address(beacon_word)
    if implementation == "" or admin == "" or beacon == "":
        return signals
    target_has_code = isinstance(target_code, str) and len(target_code) > 2
    admin_has_code = isinstance(admin_code, str) and len(admin_code) > 2
    signals["target_has_code"] = "1" if target_has_code else "0"
    signals["admin_has_code"] = "1" if admin_has_code else "0"
    if not target_has_code:
        # An EOA or burn address has no code: it is not a contract,
        # so there is no upgradeability verdict to write.
        return signals
    signals["implementation"] = implementation
    signals["admin"] = admin
    signals["beacon"] = beacon
    if admin == ZERO_ADDRESS:
        signals["admin_is_eoa"] = ""
    elif admin_has_code:
        signals["admin_is_eoa"] = "0"
    else:
        signals["admin_is_eoa"] = "1"
    signals["parse_ok"] = True
    return signals


def verdict_from_signals(signals):
    """Deterministic verdict rule. Pure function of the signals dict.

    immutable: implementation slot empty AND beacon slot empty.
    upgradeable_eoa_admin: a proxy slot is set AND the admin slot
        holds an address with no code (a single-key upgrade risk).
    upgradeable: a proxy slot is set and the admin is a contract or
        unset (UUPS: the upgrade authority lives in the
        implementation, not the EIP-1967 admin slot).
    unchecked: the source could not be fetched or parsed, or the
        target has no code, so no verdict is written for this case.
    """
    if not signals["parse_ok"]:
        return VERDICT_UNCHECKED
    implementation = signals["implementation"]
    beacon = signals["beacon"]
    if implementation == ZERO_ADDRESS and beacon == ZERO_ADDRESS:
        return VERDICT_IMMUTABLE
    if signals["admin_is_eoa"] == "1":
        return VERDICT_UPGRADEABLE_EOA_ADMIN
    return VERDICT_UPGRADEABLE


from genlayer import allow_storage
from genlayer.gl.vm import UserError


@allow_storage
class Entry:
    """One proxy upgradeability verdict. Stored as TreeMap[str, Entry]."""

    chain_id: u64
    contract_address: str
    verdict: str
    implementation: str
    admin: str
    beacon: str
    admin_is_eoa: str
    slots_url: str
    codes_url: str
    status_code: u64
    checked_seq: u64
    disputes: u64
    last_dispute_reason: str
    disputed: bool

    def __init__(
        self,
        chain_id=0,
        contract_address="",
        verdict="unchecked",
        implementation="",
        admin="",
        beacon="",
        admin_is_eoa="",
        slots_url="",
        codes_url="",
        status_code=0,
        checked_seq=0,
        disputes=0,
        last_dispute_reason="",
        disputed=False,
    ):
        self.chain_id = chain_id
        self.contract_address = contract_address
        self.verdict = verdict
        self.implementation = implementation
        self.admin = admin
        self.beacon = beacon
        self.admin_is_eoa = admin_is_eoa
        self.slots_url = slots_url
        self.codes_url = codes_url
        self.status_code = status_code
        self.checked_seq = checked_seq
        self.disputes = disputes
        self.last_dispute_reason = last_dispute_reason
        self.disputed = disputed


@allow_storage
class ProxyUpgradeabilityOracle(gl.Contract):
    admin: Address
    # Chain allowlist: True = checks allowed. Removal is a tombstone
    # (False), never a physical remove. Mirrors the other oracles.
    # Keys are str(chain_id), NOT u64: GenVM lint (E018) rejects u64
    # TreeMap keys. The Token Safety Oracle submission was rejected
    # for exactly this. list_chains converts back to int.
    chains: TreeMap[str, bool]
    chain_order: DynArray[str]
    entries: TreeMap[str, Entry]
    entry_order: DynArray[str]
    check_count: u64
    immutable_count: u64
    upgradeable_count: u64
    eoa_admin_count: u64
    total_disputes: u64
    ttl_checks: u64

    def __init__(self):
        self.admin = gl.message.sender_address
        self.check_count = 0
        self.immutable_count = 0
        self.upgradeable_count = 0
        self.eoa_admin_count = 0
        self.total_disputes = 0
        self.ttl_checks = DEFAULT_TTL_CHECKS
        for chain_id in ALLOWED_CHAINS:
            self.chains[str(chain_id)] = True
            self.chain_order.append(str(chain_id))

    # -- internal helpers (deterministic, no nondet calls) ------------

    def _require_admin(self):
        if gl.message.sender_address != self.admin:
            raise UserError("Proxy Upgradeability Oracle: only admin")

    def _normalize_contract_or_raise(self, raw_address: str) -> str:
        try:
            return normalize_contract_address(raw_address)
        except ValueError as exc:
            raise UserError(
                "Proxy Upgradeability Oracle: invalid contract address: "
                + str(exc)
            )

    def _validate_chain_or_raise(self, chain_id: u64) -> u64:
        try:
            return validate_chain_id(chain_id)
        except ValueError as exc:
            raise UserError(
                "Proxy Upgradeability Oracle: invalid chain_id: " + str(exc)
            )

    def _entry_key(self, chain_id: u64, contract_address: str) -> str:
        return str(chain_id) + "|" + contract_address

    def _is_fresh(self, entry: Entry) -> bool:
        if entry.disputed:
            return False
        return (self.check_count - entry.checked_seq) < self.ttl_checks

    def _increment_counter(self, verdict: str):
        if verdict == VERDICT_IMMUTABLE:
            self.immutable_count += 1
        elif verdict == VERDICT_UPGRADEABLE:
            self.upgradeable_count += 1
        elif verdict == VERDICT_UPGRADEABLE_EOA_ADMIN:
            self.eoa_admin_count += 1

    def _decrement_counter(self, verdict: str):
        if verdict == VERDICT_IMMUTABLE and self.immutable_count > 0:
            self.immutable_count -= 1
        elif verdict == VERDICT_UPGRADEABLE and self.upgradeable_count > 0:
            self.upgradeable_count -= 1
        elif (
            verdict == VERDICT_UPGRADEABLE_EOA_ADMIN
            and self.eoa_admin_count > 0
        ):
            self.eoa_admin_count -= 1

    def _entry_dict(self, entry: Entry, cached: bool = False) -> dict:
        return {
            "chain_id": entry.chain_id,
            "contract_address": entry.contract_address,
            "verdict": entry.verdict,
            "implementation": entry.implementation,
            "admin": entry.admin,
            "beacon": entry.beacon,
            "admin_is_eoa": entry.admin_is_eoa,
            "slots_url": entry.slots_url,
            "codes_url": entry.codes_url,
            "status_code": entry.status_code,
            "fresh": self._is_fresh(entry),
            "cached": cached,
            "checked_seq": entry.checked_seq,
            "disputes": entry.disputes,
            "last_dispute_reason": entry.last_dispute_reason,
            "disputed": entry.disputed,
        }

    def _active_chain(self, chain_id: u64) -> u64:
        chain_id = self._validate_chain_or_raise(chain_id)
        if not self.chains.get(str(chain_id), False):
            raise UserError("Proxy Upgradeability Oracle: chain not allowed")
        return chain_id

    def _dispute(self, key: str, reason: str) -> dict:
        entry = self.entries.get(key, None)
        if entry is None:
            raise UserError("Proxy Upgradeability Oracle: unknown check")
        entry.disputed = True
        entry.disputes += 1
        entry.last_dispute_reason = reason[:200]
        self.total_disputes += 1
        self.entries[key] = entry
        return self._entry_dict(entry)

    # -- views ---------------------------------------------------------

    @gl.public.view
    def get_verdict(self, chain_id: u64, contract_address: str) -> dict:
        chain_id = self._validate_chain_or_raise(chain_id)
        contract_address = self._normalize_contract_or_raise(
            contract_address
        )
        entry = self.entries.get(
            self._entry_key(chain_id, contract_address), None
        )
        if entry is None:
            return {
                "chain_id": chain_id,
                "contract_address": contract_address,
                "verdict": VERDICT_UNCHECKED,
                "fresh": False,
                "cached": False,
            }
        return self._entry_dict(entry)

    @gl.public.view
    def get_entry(self, chain_id: u64, contract_address: str) -> dict:
        return self.get_verdict(chain_id, contract_address)

    @gl.public.view
    def is_upgradeable(self, chain_id: u64, contract_address: str) -> bool:
        chain_id = self._validate_chain_or_raise(chain_id)
        contract_address = self._normalize_contract_or_raise(
            contract_address
        )
        entry = self.entries.get(
            self._entry_key(chain_id, contract_address), None
        )
        if entry is None:
            return False
        return (
            entry.verdict
            in (VERDICT_UPGRADEABLE, VERDICT_UPGRADEABLE_EOA_ADMIN)
            and self._is_fresh(entry)
        )

    @gl.public.view
    def list_entries(self, offset: u64, limit: u64) -> dict:
        total = len(self.entry_order)
        if limit == 0 or limit > MAX_LIST_LIMIT:
            limit = MAX_LIST_LIMIT
        result = []
        if offset < total:
            i = total - offset
            count = 0
            while i > 0 and count < limit:
                i -= 1
                key = self.entry_order[i]
                entry = self.entries.get(key, None)
                if entry is not None:
                    result.append(self._entry_dict(entry))
                    count += 1
        return {
            "total": total,
            "offset": offset,
            "limit": limit,
            "entries": result,
        }

    @gl.public.view
    def list_chains(self) -> dict:
        result = []
        for chain_id in self.chain_order:
            if self.chains.get(chain_id, False):
                result.append(int(chain_id))
        return {"total": len(result), "chains": result}

    @gl.public.view
    def get_stats(self) -> dict:
        return {
            "total_entries": len(self.entry_order),
            "check_count": self.check_count,
            "immutable": self.immutable_count,
            "upgradeable": self.upgradeable_count,
            "upgradeable_eoa_admin": self.eoa_admin_count,
            "total_disputes": self.total_disputes,
            "ttl_checks": self.ttl_checks,
            "admin": str(self.admin),
        }

    # -- writes: checking ----------------------------------------------

    @gl.public.write
    def check_contract(self, chain_id: u64, contract_address: str) -> dict:
        chain_id = self._active_chain(chain_id)
        contract_address = self._normalize_contract_or_raise(
            contract_address
        )
        key = self._entry_key(chain_id, contract_address)
        existing = self.entries.get(key, None)
        # Fresh, non-disputed entries are returned without a new
        # consensus round. Disputed entries always re-check.
        if existing is not None and self._is_fresh(existing):
            return self._entry_dict(existing, cached=True)

        # Snapshot consensus inputs BEFORE the nondet block. Storage is
        # never read or written inside leader_fn / validator_fn. The
        # codes batch body is built inside leader_fn because the admin
        # address only comes back from the slots batch.
        slots_url, codes_url = rpc_urls(chain_id)
        slots_body = slots_batch_body(contract_address)

        def leader_fn():
            slots_response = gl.nondet.web.post(slots_url, body=slots_body)
            if slots_response.status != 200:
                raise UserError(
                    "Proxy Upgradeability Oracle: slots fetch failed "
                    "with status " + str(slots_response.status)
                )
            slots_raw = slots_response.body or b""
            if isinstance(slots_raw, bytes):
                slots_text = slots_raw.decode("utf-8", "ignore")
            else:
                slots_text = str(slots_raw)
            slots = _parse_batch(slots_text)
            if slots is None:
                raise UserError(
                    "Proxy Upgradeability Oracle: slots data unparseable"
                )
            admin_word = slots.get(2)
            if admin_word is None:
                raise UserError(
                    "Proxy Upgradeability Oracle: slots data unparseable"
                )
            admin_address = extract_address(admin_word)
            if admin_address == "":
                raise UserError(
                    "Proxy Upgradeability Oracle: slots data unparseable"
                )
            codes_body = codes_batch_body(contract_address, admin_address)
            codes_response = gl.nondet.web.post(codes_url, body=codes_body)
            if codes_response.status != 200:
                raise UserError(
                    "Proxy Upgradeability Oracle: codes fetch failed "
                    "with status " + str(codes_response.status)
                )
            codes_raw = codes_response.body or b""
            if isinstance(codes_raw, bytes):
                codes_text = codes_raw.decode("utf-8", "ignore")
            else:
                codes_text = str(codes_raw)
            signals = derive_signals(
                chain_id,
                contract_address,
                slots_url,
                codes_url,
                slots_response.status,
                slots_text,
                codes_response.status,
                codes_text,
            )
            if not signals["parse_ok"]:
                raise UserError(
                    "Proxy Upgradeability Oracle: RPC data unparseable "
                    "or target has no code"
                )
            return signals

        def validator_fn(leaders_res):
            # Leader errors are not agreed on in v1: a failed fetch
            # disagrees and retries with another leader instead of
            # writing anything. See SafeLink's CONSENSUS.md.
            if not isinstance(leaders_res, gl.vm.Return):
                return False
            leader = leaders_res.calldata
            if not isinstance(leader, dict):
                return False
            if leader.get("parse_ok") is not True:
                return False
            mine = leader_fn()
            if mine.get("parse_ok") is not True:
                return False
            for key in COMPARED_SIGNAL_KEYS:
                if mine.get(key) != leader.get(key):
                    return False
            if verdict_from_signals(mine) != verdict_from_signals(leader):
                return False
            return True

        signals = gl.vm.run_nondet_unsafe(leader_fn, validator_fn)
        verdict = verdict_from_signals(signals)

        self.check_count += 1
        entry = Entry(
            chain_id=chain_id,
            contract_address=contract_address,
            verdict=verdict,
            implementation=signals["implementation"],
            admin=signals["admin"],
            beacon=signals["beacon"],
            admin_is_eoa=signals["admin_is_eoa"],
            slots_url=signals["slots_url"],
            codes_url=signals["codes_url"],
            status_code=int(signals["status_code"]),
            checked_seq=self.check_count,
            disputes=0 if existing is None else existing.disputes,
            last_dispute_reason=(
                "" if existing is None else existing.last_dispute_reason
            ),
            disputed=False,
        )
        if existing is None:
            self.entry_order.append(key)
        else:
            self._decrement_counter(existing.verdict)
        self._increment_counter(verdict)
        self.entries[key] = entry
        return self._entry_dict(entry)

    # -- writes: disputes -----------------------------------------------

    @gl.public.write
    def dispute_contract(
        self, chain_id: u64, contract_address: str, reason: str
    ) -> dict:
        chain_id = self._validate_chain_or_raise(chain_id)
        contract_address = self._normalize_contract_or_raise(
            contract_address
        )
        return self._dispute(
            self._entry_key(chain_id, contract_address), reason
        )

    @gl.public.write
    def request_recheck(self, chain_id: u64, contract_address: str) -> dict:
        chain_id = self._validate_chain_or_raise(chain_id)
        contract_address = self._normalize_contract_or_raise(
            contract_address
        )
        return self._dispute(
            self._entry_key(chain_id, contract_address), "recheck requested"
        )

    # -- writes: admin ---------------------------------------------------

    @gl.public.write
    def add_chain(self, chain_id: u64) -> dict:
        self._require_admin()
        if isinstance(chain_id, bool) or not isinstance(chain_id, int):
            raise UserError(
                "Proxy Upgradeability Oracle: chain_id must be an int"
            )
        if chain_id <= 0:
            raise UserError(
                "Proxy Upgradeability Oracle: chain_id must be > 0"
            )
        if self.chains.get(str(chain_id), False):
            raise UserError(
                "Proxy Upgradeability Oracle: chain already allowed"
            )
        self.chains[str(chain_id)] = True
        self.chain_order.append(str(chain_id))
        return self.list_chains()

    @gl.public.write
    def remove_chain(self, chain_id: u64) -> dict:
        self._require_admin()
        if isinstance(chain_id, bool) or not isinstance(chain_id, int):
            raise UserError(
                "Proxy Upgradeability Oracle: chain_id must be an int"
            )
        if not self.chains.get(str(chain_id), False):
            raise UserError(
                "Proxy Upgradeability Oracle: chain not allowed"
            )
        # Tombstone, not a physical remove: DynArray has no verified
        # remove/clear/pop.
        self.chains[str(chain_id)] = False
        return self.list_chains()

    @gl.public.write
    def set_ttl_checks(self, ttl: u64) -> dict:
        self._require_admin()
        if ttl == 0:
            raise UserError("Proxy Upgradeability Oracle: ttl must be > 0")
        self.ttl_checks = ttl
        return {"ttl_checks": self.ttl_checks}
