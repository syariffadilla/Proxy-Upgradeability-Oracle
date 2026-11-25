"""Direct-mode tests: the REAL Proxy Upgradeability Oracle contract
executed by the GenVM direct engine (gltest).

Run from the proxy-upgradeability-oracle/ directory with SafeLink's
venv (it already has genlayer-test 0.29.2 + the cached v0.2.16 GenVM
tarball):
    ../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/gltest tests-direct -q

These tests live OUTSIDE tests/ on purpose: plain `pytest` cannot run
them (they need the gltest direct fixtures), and the stub suite in
tests/ cannot run under gltest's direct plugin. See TEST_LOG.md.

Web in gltest direct mode is ALWAYS mocked (unmocked fetches raise
MockNotFoundError — there is no live fallthrough). So every demo uses
REAL JSON-RPC batch response bytes, fetched live 25 Nov 2026 by curl
and saved at tests-direct/fixtures/rpc-*.json. Each check is two
POSTs: a 3-call slots batch (implementation/admin/beacon) and a
2-call codes batch (target code, admin code), each to its own pinned
provider — gltest mock_web matches on URL + method, so the two
batches need distinct URLs, which the pinned provider map gives
them:
* USDS (Eth, dRPC slots + Blast codes) — implementation set, admin
  slot empty (UUPS) → UPGRADEABLE.
* WETH (Eth) — slots all zero → IMMUTABLE.
* Beacon proxy 0x1c11... (Eth) — beacon slot set → UPGRADEABLE.
* Binance-Peg USDC (BSC, dataseed slots + dataseed1 codes) —
  implementation set, admin is an EOA (code "0x") →
  UPGRADEABLE_EOA_ADMIN.
* WBNB (BSC) — slots all zero → IMMUTABLE.
* Dead address (Eth) — target code "0x" → no verdict written.
The contract parses genuine RPC data under the real engine.
"""

import json
from pathlib import Path

import pytest

# Pin the GenVM release explicitly: the loader's "latest" resolution
# currently points at v0.3.0-rc7, whose genvm-universal.tar.xz asset
# 404s (see SafeLink TEST_LOG.md). v0.2.16 is the release GrantFlow's
# direct tests pinned in Oct 2026.
SDK_VERSION = "v0.2.16"

HERE = Path(__file__).resolve().parent
CONTRACT = str(HERE.parent / "contracts" / "proxy_upgradeability_oracle.py")
FIXTURES = HERE / "fixtures"

USDS = "0xdc035d45d973e3ec169d2276ddab16f1e407384f"
USDS_IMPL = "0x1923dfee706a8e78157416c29cbccfde7cdf4102"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
BEACON_PROXY = "0x1c11e6c34ab842cd60bbdf0244ea963fc93eee3a"
BEACON_PROXY_BEACON = "0x0000000fa2f1205260e20aa54866bd017db59f7c"
BUSDC = "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d"
BUSDC_IMPL = "0xba5fe23f8a3a24bed3236f05f2fcf35fd0bf0b5c"
BUSDC_ADMIN = "0xd2f93484f2d319194cba95c5171b18c1d8cfd6c4"
WBNB = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
DEAD = "0x0000000000000000000000000000000000000001"
ZERO_ADDRESS = "0x" + "0" * 40


def _fixture(name):
    return (FIXTURES / name).read_text()


USDS_SLOTS = _fixture("rpc-eth-usds-slots.json")
USDS_CODES = _fixture("rpc-eth-usds-codes.json")
WETH_SLOTS = _fixture("rpc-eth-weth-slots.json")
WETH_CODES = _fixture("rpc-eth-weth-codes.json")
BEACON_SLOTS = _fixture("rpc-eth-beacon-slots.json")
BEACON_CODES = _fixture("rpc-eth-beacon-codes.json")
BUSDC_SLOTS = _fixture("rpc-bsc-busdc-slots.json")
BUSDC_CODES = _fixture("rpc-bsc-busdc-codes.json")
WBNB_SLOTS = _fixture("rpc-bsc-wbnb-slots.json")
WBNB_CODES = _fixture("rpc-bsc-wbnb-codes.json")
DEAD_SLOTS = _fixture("rpc-eth-dead-slots.json")
DEAD_CODES = _fixture("rpc-eth-dead-codes.json")


def _deploy(direct_deploy):
    return direct_deploy(CONTRACT, sdk_version=SDK_VERSION)


def _mock_rpc(direct_vm, slots_body, codes_body, bsc=False):
    if bsc:
        direct_vm.mock_web(
            r"bsc-dataseed\.binance\.org",
            {"method": "POST", "status": 200, "body": slots_body},
        )
        direct_vm.mock_web(
            r"bsc-dataseed1\.binance\.org",
            {"method": "POST", "status": 200, "body": codes_body},
        )
    else:
        direct_vm.mock_web(
            r"eth\.drpc\.org",
            {"method": "POST", "status": 200, "body": slots_body},
        )
        direct_vm.mock_web(
            r"eth-mainnet\.public\.blastapi\.io",
            {"method": "POST", "status": 200, "body": codes_body},
        )


def test_deploy_defaults(direct_deploy, direct_owner):
    oracle = _deploy(direct_deploy)
    stats = oracle.get_stats()
    assert stats["total_entries"] == 0
    assert stats["check_count"] == 0
    assert stats["immutable"] == 0
    assert stats["upgradeable"] == 0
    assert stats["upgradeable_eoa_admin"] == 0
    assert stats["ttl_checks"] == 1000
    assert stats["admin"].lower() == "0x" + direct_owner.hex()
    assert oracle.list_chains()["chains"] == [1, 56]


def test_usds_real_body_upgradeable_and_validator_agrees(
    direct_deploy, direct_vm
):
    oracle = _deploy(direct_deploy)
    _mock_rpc(direct_vm, USDS_SLOTS, USDS_CODES)
    result = oracle.check_contract(1, USDS)
    assert result["verdict"] == "upgradeable"
    assert result["implementation"] == USDS_IMPL
    assert result["admin"] == ZERO_ADDRESS
    assert result["beacon"] == ZERO_ADDRESS
    assert result["admin_is_eoa"] == ""
    assert result["status_code"] == 200
    assert direct_vm.run_validator() is True
    assert oracle.get_stats()["upgradeable"] == 1
    assert oracle.is_upgradeable(1, USDS) is True


def test_weth_real_body_immutable_and_validator_agrees(
    direct_deploy, direct_vm
):
    oracle = _deploy(direct_deploy)
    _mock_rpc(direct_vm, WETH_SLOTS, WETH_CODES)
    result = oracle.check_contract(1, WETH)
    assert result["verdict"] == "immutable"
    assert result["implementation"] == ZERO_ADDRESS
    assert result["beacon"] == ZERO_ADDRESS
    assert direct_vm.run_validator() is True
    assert oracle.get_stats()["immutable"] == 1
    assert oracle.is_upgradeable(1, WETH) is False


def test_beacon_real_body_upgradeable_and_validator_agrees(
    direct_deploy, direct_vm
):
    oracle = _deploy(direct_deploy)
    _mock_rpc(direct_vm, BEACON_SLOTS, BEACON_CODES)
    result = oracle.check_contract(1, BEACON_PROXY)
    assert result["verdict"] == "upgradeable"
    assert result["implementation"] == ZERO_ADDRESS
    assert result["beacon"] == BEACON_PROXY_BEACON
    assert direct_vm.run_validator() is True
    assert oracle.get_stats()["upgradeable"] == 1


def test_busdc_real_body_eoa_admin_and_validator_agrees(
    direct_deploy, direct_vm
):
    oracle = _deploy(direct_deploy)
    _mock_rpc(direct_vm, BUSDC_SLOTS, BUSDC_CODES, bsc=True)
    result = oracle.check_contract(56, BUSDC)
    assert result["verdict"] == "upgradeable_eoa_admin"
    assert result["implementation"] == BUSDC_IMPL
    assert result["admin"] == BUSDC_ADMIN
    assert result["admin_is_eoa"] == "1"
    assert direct_vm.run_validator() is True
    assert oracle.get_stats()["upgradeable_eoa_admin"] == 1
    assert oracle.is_upgradeable(56, BUSDC) is True


def test_wbnb_real_body_immutable_and_validator_agrees(
    direct_deploy, direct_vm
):
    oracle = _deploy(direct_deploy)
    _mock_rpc(direct_vm, WBNB_SLOTS, WBNB_CODES, bsc=True)
    result = oracle.check_contract(56, WBNB)
    assert result["verdict"] == "immutable"
    assert direct_vm.run_validator() is True
    assert oracle.get_stats()["immutable"] == 1


def test_dead_real_body_writes_nothing(direct_deploy, direct_vm):
    oracle = _deploy(direct_deploy)
    _mock_rpc(direct_vm, DEAD_SLOTS, DEAD_CODES)
    with pytest.raises(Exception):
        oracle.check_contract(1, DEAD)
    assert oracle.get_stats()["total_entries"] == 0
    assert oracle.get_stats()["check_count"] == 0


def test_validator_disagrees_when_body_changes(direct_deploy, direct_vm):
    oracle = _deploy(direct_deploy)
    _mock_rpc(direct_vm, USDS_SLOTS, USDS_CODES)
    result = oracle.check_contract(1, USDS)
    assert result["verdict"] == "upgradeable"
    # The validator re-fetches and now sees the same contract with
    # the implementation slot zeroed — the record still parses, but
    # the signals disagree (implementation address).
    direct_vm.clear_mocks()
    _mock_rpc(direct_vm, WETH_SLOTS, USDS_CODES)
    assert direct_vm.run_validator() is False


def test_fetch_failure_writes_nothing(direct_deploy, direct_vm):
    oracle = _deploy(direct_deploy)
    direct_vm.mock_web(
        r"eth\.drpc\.org",
        {"method": "POST", "status": 500, "body": "internal error"},
    )
    direct_vm.mock_web(
        r"eth-mainnet\.public\.blastapi\.io",
        {"method": "POST", "status": 200, "body": USDS_CODES},
    )
    with pytest.raises(Exception):
        oracle.check_contract(1, USDS)
    assert oracle.get_stats()["total_entries"] == 0
    assert oracle.get_stats()["check_count"] == 0


def test_malformed_body_writes_nothing(direct_deploy, direct_vm):
    oracle = _deploy(direct_deploy)
    direct_vm.mock_web(
        r"eth\.drpc\.org",
        {"method": "POST", "status": 200, "body": "{not json"},
    )
    direct_vm.mock_web(
        r"eth-mainnet\.public\.blastapi\.io",
        {"method": "POST", "status": 200, "body": USDS_CODES},
    )
    with pytest.raises(Exception):
        oracle.check_contract(1, USDS)
    assert oracle.get_stats()["total_entries"] == 0
    assert oracle.get_stats()["check_count"] == 0


def test_bad_address_rejected(direct_deploy, direct_vm):
    oracle = _deploy(direct_deploy)
    _mock_rpc(direct_vm, USDS_SLOTS, USDS_CODES)
    with pytest.raises(Exception):
        oracle.check_contract(1, "not-an-address")
