"""Pure logic for the Proxy Upgradeability Oracle (no GenLayer import).

Unit-tested with plain pytest. The contract file
contracts/proxy_upgradeability_oracle.py contains byte-identical
copies of the pure functions below (normalize_contract_address,
validate_chain_id, rpc_urls, slots_batch_body, codes_batch_body,
extract_address, _parse_batch, derive_signals, verdict_from_signals)
because a single-file GenLayer contract cannot import a sibling
module on-chain. tests/test_contract_sync.py fails the build if the
copies drift.

Design: a check is TWO JSON-RPC batch POSTs to pinned public RPCs.
Batch 1 (slots, 3 calls) reads the EIP-1967 implementation, admin and
beacon slots. Batch 2 (codes, 2 calls) reads eth_getCode of the target
and of the admin address from batch 1. Two providers per chain are
pinned because the free tier of the slots provider (dRPC) caps
batches at 3 requests, and because two distinct URLs let the GenVM
direct suite mock each batch separately (gltest mock_web matches on
URL + method only). Validators re-run both batches and must agree
exactly on the compared fields; disagreement writes nothing.

Slots (EIP-1967):
  implementation 0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc
  admin         0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103
  beacon        0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50

Verdict rule (deterministic, no LLM anywhere):
  unchecked: the target has no code (EOA / burn address), any RPC
      failure, non-200, unparseable body, or a batch item error.
      No verdict is ever written for these.
  immutable: implementation slot empty AND beacon slot empty.
      The contract is not behind an EIP-1967 proxy.
  upgradeable_eoa_admin: implementation or beacon set AND the admin
      slot holds an address with no code (an EOA). One key can
      upgrade the contract.
  upgradeable: implementation or beacon set, admin is a contract or
      unset (UUPS: the upgrade authority lives in the implementation).
"""

import json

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
