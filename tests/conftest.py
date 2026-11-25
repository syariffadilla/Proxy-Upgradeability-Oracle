"""Test harness: a minimal fake ``genlayer`` module.

Adapted from the Token Safety Oracle's tests/conftest.py (same stub
semantics), extended with POST: the Proxy Upgradeability Oracle
fetches JSON-RPC batches with POST and nothing else. The real
GenLayer SDK / GenVM runner is NOT installed here, so the contract
is loaded with this stub. The stub emulates the documented semantics
just enough to exercise the contract end to end off-chain:

* ``@gl.public.view`` / ``@gl.public.write`` are identity decorators.
* ``gl.message.sender_address`` is a settable attribute (the caller).
* ``gl.nondet.web.post(url, body)`` serves canned responses from
  ``WEB_RESPONSES`` keyed by URL and records every call in
  ``WEB_CALLS``. A list value is consumed in order: the leader's
  fetch pops the first entry, the validator's re-fetch pops the
  second — this is how tests change the source between the leader's
  fetch and the validator's re-fetch. The request body is NOT
  matched; the call order is fixed by the contract (slots batch,
  then codes batch), so order is the match.
* ``gl.vm.run_nondet_unsafe(leader_fn, validator_fn)`` calls the
  leader, wraps the result in ``gl.vm.Return``, calls the validator,
  and returns the leader's value only if the validator agrees.
  Disagreement (or a leader error the validator does not agree
  with) raises RuntimeError — the stub's emulation of "transaction
  undetermined, no state change".
* ``TreeMap`` / ``DynArray`` are dict / list subclasses; ``u64`` etc.
  are plain ``int``; ``Address`` is ``str``.

These are DIRECT-mode tests: they prove the contract's logic, state
machine and validator agreement — they do NOT prove the contract
passes GenVM lint or Studio consensus. That step is still open; see
README.md.
"""

import importlib.util
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS_DIR = ROOT / "contracts"
FIXTURES_DIR = ROOT / "tests-direct" / "fixtures"
sys.path.insert(0, str(CONTRACTS_DIR))

import proxy_upgradeability_logic  # noqa: E402  (pure logic, no GenLayer import)

# ---------------------------------------------------------------- fake gl

WEB_RESPONSES = {}
WEB_CALLS = []


class _FakeResponse:
    def __init__(self, status, body):
        # Mirrors the real SDK Response dataclass: fields are `status`
        # (not `status_code`) and `body` (bytes).
        self.status = status
        self.body = body.encode("utf-8") if isinstance(body, str) else body


def _serve(store, calls, key):
    calls.append(key)
    if key not in store:
        return _FakeResponse(404, "not found")
    value = store[key]
    if isinstance(value, list):
        # Consumed in order: lets tests change the source between the
        # leader's fetch and the validator's re-fetch.
        status_code, body = value.pop(0)
    else:
        status_code, body = value
    return _FakeResponse(status_code, body)


class _FakeWeb:
    @staticmethod
    def get(url):
        return _serve(WEB_RESPONSES, WEB_CALLS, url)

    @staticmethod
    def post(url, body=None):
        return _serve(WEB_RESPONSES, WEB_CALLS, url)


class _UserError(Exception):
    pass


class _VMError(Exception):
    pass


class _Return:
    def __init__(self, calldata):
        self.calldata = calldata


class _LeaderError:
    """Non-Return result: the leader raised instead of returning."""

    def __init__(self, error):
        self.error = error


def _run_nondet_unsafe(leader_fn, validator_fn):
    try:
        value = leader_fn()
    except Exception as exc:  # leader raised (e.g. gl.UserError on 404)
        agreed = validator_fn(_LeaderError(exc))
        if agreed:
            raise exc
        raise RuntimeError("consensus failed: leader error not agreed")
    if validator_fn(_Return(value)):
        return value
    raise RuntimeError("consensus failed: validator disagreed")


def _make_fake_genlayer():
    fake = types.ModuleType("genlayer")

    class _TreeMap(dict):
        def __class_getitem__(cls, item):
            return cls

    class _DynArray(list):
        def __class_getitem__(cls, item):
            return cls

    def _storage_default(annotation):
        if annotation is _TreeMap:
            return {}
        if annotation is _DynArray:
            return []
        if annotation is int:
            return 0
        if annotation is bool:
            return False
        if annotation is str:
            return ""
        return None

    class _ContractBase:
        def __init_subclass__(cls, **kwargs):
            super().__init_subclass__(**kwargs)
            orig_init = cls.__init__

            def wrapped_init(self, *args, **kwargs):
                for name, ann in cls.__annotations__.items():
                    setattr(self, name, _storage_default(ann))
                orig_init(self, *args, **kwargs)

            cls.__init__ = wrapped_init

    class _Public:
        @staticmethod
        def view(fn):
            return fn

        @staticmethod
        def write(fn):
            return fn

    class _Message:
        sender_address = "0x00000000000000000000000000000000000000A1"

    fake.public = _Public()
    fake.message = _Message()
    fake.UserError = _UserError
    fake.VMError = _VMError
    fake.allow_storage = lambda cls: cls
    fake.Contract = _ContractBase
    fake.Address = str
    fake.TreeMap = _TreeMap
    fake.DynArray = _DynArray
    fake.u64 = int
    fake.u256 = int
    fake.u32 = int
    fake.i32 = int
    fake.i64 = int
    fake.vm = types.SimpleNamespace(
        Return=_Return,
        Result=_Return,
        UserError=_UserError,
        VMError=_VMError,
        run_nondet_unsafe=_run_nondet_unsafe,
    )
    fake.nondet = types.SimpleNamespace(web=_FakeWeb())
    fake.gl = fake
    fake.__all__ = [
        "gl",
        "allow_storage",
        "Contract",
        "public",
        "message",
        "UserError",
        "VMError",
        "Address",
        "TreeMap",
        "DynArray",
        "u64",
        "u256",
        "u32",
        "i32",
        "i64",
        "vm",
        "nondet",
    ]
    return fake


def load_contract():
    """Load contracts/proxy_upgradeability_oracle.py with the fake genlayer module."""
    fake = _make_fake_genlayer()
    # The contract imports UserError from the REAL SDK location
    # (genlayer.gl.vm) — the fake must expose that submodule path too.
    gl_mod = types.ModuleType("genlayer.gl")
    vm_mod = types.ModuleType("genlayer.gl.vm")
    vm_mod.UserError = _UserError
    vm_mod.VMError = _VMError
    vm_mod.Return = _Return
    vm_mod.run_nondet_unsafe = _run_nondet_unsafe
    gl_mod.vm = vm_mod
    fake.__path__ = []  # make the fake importable as a package
    sys.modules["genlayer"] = fake
    sys.modules["genlayer.gl"] = gl_mod
    sys.modules["genlayer.gl.vm"] = vm_mod
    spec = importlib.util.spec_from_file_location(
        "proxy_upgradeability_contract",
        CONTRACTS_DIR / "proxy_upgradeability_oracle.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, fake


def reset_web():
    WEB_RESPONSES.clear()
    WEB_CALLS.clear()


def set_sender(fake, address):
    fake.message.sender_address = address


ADMIN = "0x00000000000000000000000000000000000000A1"
OTHER = "0x00000000000000000000000000000000000000B2"

# Pinned RPC URLs (must match contracts/proxy_upgradeability_logic.py).
SLOTS_ETH = "https://eth.drpc.org"
CODES_ETH = "https://eth-mainnet.public.blastapi.io"
SLOTS_BSC = "https://bsc-dataseed.binance.org"
CODES_BSC = "https://bsc-dataseed1.binance.org"

ZERO_WORD = "0x" + "0" * 64
ZERO_ADDRESS = "0x" + "0" * 40

# Live-verified demos (25 Nov 2026, eth_getStorageAt / eth_getCode
# fetched live by curl; full batch bodies saved at
# tests-direct/fixtures/).
# USDS on Eth — UUPS proxy, implementation set, admin slot empty.
USDS = "0xdc035d45d973e3ec169d2276ddab16f1e407384f"
USDS_IMPL = "0x1923dfee706a8e78157416c29cbccfde7cdf4102"
# WETH on Eth — not a proxy, slots all zero.
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
# Beacon proxy on Eth (Arkham label) — beacon slot set.
BEACON_PROXY = "0x1c11e6c34ab842cd60bbdf0244ea963fc93eee3a"
BEACON_PROXY_BEACON = "0x0000000fa2f1205260e20aa54866bd017db59f7c"
# Binance-Peg USDC on BSC — implementation set, admin is an EOA.
BUSDC = "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d"
BUSDC_IMPL = "0xba5fe23f8a3a24bed3236f05f2fcf35fd0bf0b5c"
BUSDC_ADMIN = "0xd2f93484f2d319194cba95c5171b18c1d8cfd6c4"
# WBNB on BSC — not a proxy, slots all zero.
WBNB = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
# Dead address — no code, so no verdict is ever written.
DEAD = "0x0000000000000000000000000000000000000001"

# Short non-empty bytecode stands in for real contract code in the
# synthetic builders below; the real fixture files carry the genuine
# bytes fetched live.
SOME_CODE = "0x608060405260043610610166576000357c01000000000000000000000000"


def _word(address):
    """Encode an address as a 32-byte storage word (right-aligned)."""
    return "0x" + "0" * 24 + address[2:].lower()


def slots_json(impl_address, admin_address, beacon_address):
    """Build a 3-item slots batch response from addresses."""
    return json.dumps(
        [
            {"jsonrpc": "2.0", "id": 1, "result": _word(impl_address)},
            {"jsonrpc": "2.0", "id": 2, "result": _word(admin_address)},
            {"jsonrpc": "2.0", "id": 3, "result": _word(beacon_address)},
        ]
    )


def codes_json(target_code, admin_code):
    """Build a 2-item codes batch response from bytecode strings."""
    return json.dumps(
        [
            {"jsonrpc": "2.0", "id": 1, "result": target_code},
            {"jsonrpc": "2.0", "id": 2, "result": admin_code},
        ]
    )


def fixture(name):
    """Read a real RPC batch body saved under tests-direct/fixtures/."""
    return (FIXTURES_DIR / name).read_text()


def usds_slots_json():
    return slots_json(USDS_IMPL, ZERO_ADDRESS, ZERO_ADDRESS)


def usds_codes_json():
    return codes_json(SOME_CODE, "0x")


def weth_slots_json():
    return slots_json(ZERO_ADDRESS, ZERO_ADDRESS, ZERO_ADDRESS)


def weth_codes_json():
    return codes_json(SOME_CODE, "0x")


def beacon_slots_json():
    return slots_json(ZERO_ADDRESS, ZERO_ADDRESS, BEACON_PROXY_BEACON)


def beacon_codes_json():
    return codes_json(SOME_CODE, "0x")


def busdc_slots_json():
    return slots_json(BUSDC_IMPL, BUSDC_ADMIN, ZERO_ADDRESS)


def busdc_codes_json():
    return codes_json(SOME_CODE, "0x")


def wbnb_slots_json():
    return slots_json(ZERO_ADDRESS, ZERO_ADDRESS, ZERO_ADDRESS)


def wbnb_codes_json():
    return codes_json(SOME_CODE, "0x")


def dead_slots_json():
    return slots_json(ZERO_ADDRESS, ZERO_ADDRESS, ZERO_ADDRESS)


def dead_codes_json():
    return codes_json("0x", "0x")


def mock_check(slots_url, codes_url, slots_body, codes_body):
    """Register one leader + one validator round for a check.

    Each URL gets the same body twice (leader fetch, validator
    re-fetch), consumed in order by the stub.
    """
    WEB_RESPONSES[slots_url] = [(200, slots_body), (200, slots_body)]
    WEB_RESPONSES[codes_url] = [(200, codes_body), (200, codes_body)]


def mock_check_eth_usds():
    mock_check(SLOTS_ETH, CODES_ETH, usds_slots_json(), usds_codes_json())


def mock_check_eth_weth():
    mock_check(SLOTS_ETH, CODES_ETH, weth_slots_json(), weth_codes_json())


def mock_check_eth_beacon():
    mock_check(
        SLOTS_ETH, CODES_ETH, beacon_slots_json(), beacon_codes_json()
    )


def mock_check_bsc_busdc():
    mock_check(SLOTS_BSC, CODES_BSC, busdc_slots_json(), busdc_codes_json())


def mock_check_bsc_wbnb():
    mock_check(SLOTS_BSC, CODES_BSC, wbnb_slots_json(), wbnb_codes_json())


def mock_check_eth_dead():
    mock_check(SLOTS_ETH, CODES_ETH, dead_slots_json(), dead_codes_json())
