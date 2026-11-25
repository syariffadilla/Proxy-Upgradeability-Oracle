"""Contract end-to-end tests with the fake genlayer stub (conftest.py)."""

import pytest

from conftest import (
    ADMIN,
    BEACON_PROXY,
    BEACON_PROXY_BEACON,
    BUSDC,
    BUSDC_ADMIN,
    BUSDC_IMPL,
    CODES_BSC,
    CODES_ETH,
    DEAD,
    OTHER,
    SLOTS_BSC,
    SLOTS_ETH,
    SOME_CODE,
    USDS,
    USDS_IMPL,
    WEB_CALLS,
    WEB_RESPONSES,
    WBNB,
    WETH,
    ZERO_ADDRESS,
    busdc_codes_json,
    busdc_slots_json,
    codes_json,
    load_contract,
    mock_check_bsc_busdc,
    mock_check_bsc_wbnb,
    mock_check_eth_beacon,
    mock_check_eth_dead,
    mock_check_eth_usds,
    mock_check_eth_weth,
    reset_web,
    set_sender,
    usds_codes_json,
    usds_slots_json,
    weth_slots_json,
)


@pytest.fixture
def oracle():
    reset_web()
    module, fake = load_contract()
    contract = module.ProxyUpgradeabilityOracle()
    set_sender(fake, ADMIN)
    return contract, fake


# -- admin: chains ----------------------------------------------------------


def test_deploy_defaults(oracle):
    contract, _ = oracle
    stats = contract.get_stats()
    assert stats["total_entries"] == 0
    assert stats["check_count"] == 0
    assert stats["immutable"] == 0
    assert stats["upgradeable"] == 0
    assert stats["upgradeable_eoa_admin"] == 0
    assert stats["ttl_checks"] == 1000
    assert contract.list_chains()["chains"] == [1, 56]
    assert stats["admin"] == ADMIN


def test_add_and_remove_chain(oracle):
    contract, _ = oracle
    contract.add_chain(137)
    assert 137 in contract.list_chains()["chains"]
    contract.remove_chain(137)
    assert 137 not in contract.list_chains()["chains"]
    with pytest.raises(Exception):
        contract.check_contract(137, WBNB)


def test_add_chain_duplicate_and_bad_rejected(oracle):
    contract, _ = oracle
    with pytest.raises(Exception):
        contract.add_chain(1)
    with pytest.raises(Exception):
        contract.add_chain(0)
    with pytest.raises(Exception):
        contract.add_chain(-5)
    with pytest.raises(Exception):
        contract.remove_chain(137)


def test_admin_guards(oracle):
    contract, fake = oracle
    set_sender(fake, OTHER)
    with pytest.raises(Exception):
        contract.add_chain(137)
    with pytest.raises(Exception):
        contract.remove_chain(1)
    with pytest.raises(Exception):
        contract.set_ttl_checks(5)
    set_sender(fake, ADMIN)
    contract.set_ttl_checks(5)
    assert contract.get_stats()["ttl_checks"] == 5


def test_set_ttl_checks(oracle):
    contract, _ = oracle
    with pytest.raises(Exception):
        contract.set_ttl_checks(0)
    contract.set_ttl_checks(10)
    assert contract.get_stats()["ttl_checks"] == 10


# -- checks: verdicts -------------------------------------------------------


def test_check_usds_upgradeable(oracle):
    contract, _ = oracle
    mock_check_eth_usds()
    result = contract.check_contract(1, USDS)
    assert result["verdict"] == "upgradeable"
    assert result["implementation"] == USDS_IMPL
    assert result["admin"] == ZERO_ADDRESS
    assert result["beacon"] == ZERO_ADDRESS
    assert result["admin_is_eoa"] == ""
    assert result["status_code"] == 200
    assert result["cached"] is False
    assert contract.is_upgradeable(1, USDS) is True
    assert contract.get_stats()["upgradeable"] == 1


def test_check_uppercase_address_normalized(oracle):
    contract, _ = oracle
    mock_check_eth_usds()
    result = contract.check_contract(1, USDS.upper())
    assert result["contract_address"] == USDS
    assert result["verdict"] == "upgradeable"


def test_check_bad_address_and_chain_rejected(oracle):
    contract, _ = oracle
    with pytest.raises(Exception):
        contract.check_contract(1, "not-an-address")
    with pytest.raises(Exception):
        contract.check_contract(8453, USDS)
    with pytest.raises(Exception):
        contract.check_contract(1, "0x123")


def test_check_weth_immutable(oracle):
    contract, _ = oracle
    mock_check_eth_weth()
    result = contract.check_contract(1, WETH)
    assert result["verdict"] == "immutable"
    assert result["implementation"] == ZERO_ADDRESS
    assert result["beacon"] == ZERO_ADDRESS
    assert contract.is_upgradeable(1, WETH) is False
    assert contract.get_stats()["immutable"] == 1


def test_check_beacon_proxy_upgradeable(oracle):
    contract, _ = oracle
    mock_check_eth_beacon()
    result = contract.check_contract(1, BEACON_PROXY)
    assert result["verdict"] == "upgradeable"
    assert result["implementation"] == ZERO_ADDRESS
    assert result["beacon"] == BEACON_PROXY_BEACON
    assert contract.is_upgradeable(1, BEACON_PROXY) is True


def test_check_busdc_eoa_admin(oracle):
    contract, _ = oracle
    mock_check_bsc_busdc()
    result = contract.check_contract(56, BUSDC)
    assert result["verdict"] == "upgradeable_eoa_admin"
    assert result["implementation"] == BUSDC_IMPL
    assert result["admin"] == BUSDC_ADMIN
    assert result["admin_is_eoa"] == "1"
    assert contract.is_upgradeable(56, BUSDC) is True
    assert contract.get_stats()["upgradeable_eoa_admin"] == 1


def test_check_wbnb_immutable(oracle):
    contract, _ = oracle
    mock_check_bsc_wbnb()
    result = contract.check_contract(56, WBNB)
    assert result["verdict"] == "immutable"
    assert contract.get_stats()["immutable"] == 1


def test_get_verdict_unknown_is_unchecked(oracle):
    contract, _ = oracle
    got = contract.get_verdict(1, USDS)
    assert got["verdict"] == "unchecked"
    assert got["cached"] is False
    assert contract.is_upgradeable(1, USDS) is False


# -- caching, disputes, rechecks --------------------------------------------


def test_fresh_entry_is_cached_no_refetch(oracle):
    contract, _ = oracle
    mock_check_eth_usds()
    contract.check_contract(1, USDS)
    assert len(WEB_CALLS) == 4  # slots + codes, leader + validator
    result = contract.check_contract(1, USDS)
    assert result["cached"] is True
    assert result["verdict"] == "upgradeable"
    assert len(WEB_CALLS) == 4  # no new fetches


def test_dispute_forces_recheck(oracle):
    contract, _ = oracle
    mock_check_eth_usds()
    contract.check_contract(1, USDS)
    contract.dispute_contract(1, USDS, "impl changed?")
    assert contract.get_verdict(1, USDS)["disputed"] is True
    mock_check_eth_usds()
    result = contract.check_contract(1, USDS)
    assert result["cached"] is False
    assert result["verdict"] == "upgradeable"
    assert result["disputed"] is False
    assert result["disputes"] == 1


def test_request_recheck_marks_disputed(oracle):
    contract, _ = oracle
    mock_check_eth_usds()
    contract.check_contract(1, USDS)
    contract.request_recheck(1, USDS)
    got = contract.get_verdict(1, USDS)
    assert got["disputed"] is True
    assert got["last_dispute_reason"] == "recheck requested"


def test_dispute_unknown_check_rejected(oracle):
    contract, _ = oracle
    with pytest.raises(Exception):
        contract.dispute_contract(1, USDS, "nope")


# -- failure modes: nothing is written --------------------------------------


def test_dead_address_writes_nothing(oracle):
    contract, _ = oracle
    mock_check_eth_dead()
    with pytest.raises(Exception):
        contract.check_contract(1, DEAD)
    assert contract.get_stats()["total_entries"] == 0
    assert contract.get_stats()["check_count"] == 0
    assert contract.get_verdict(1, DEAD)["verdict"] == "unchecked"


def test_fetch_404_writes_nothing(oracle):
    contract, _ = oracle
    WEB_RESPONSES[SLOTS_ETH] = (404, "not found")
    WEB_RESPONSES[CODES_ETH] = (404, "not found")
    with pytest.raises(Exception):
        contract.check_contract(1, USDS)
    assert contract.get_stats()["total_entries"] == 0
    assert contract.get_stats()["check_count"] == 0


def test_unparseable_body_writes_nothing(oracle):
    contract, _ = oracle
    WEB_RESPONSES[SLOTS_ETH] = (200, "{not json")
    WEB_RESPONSES[CODES_ETH] = (200, "{not json")
    with pytest.raises(Exception):
        contract.check_contract(1, USDS)
    assert contract.get_stats()["total_entries"] == 0
    assert contract.get_stats()["check_count"] == 0


def test_validator_disagreement_writes_nothing(oracle):
    contract, _ = oracle
    # Leader sees USDS (upgradeable); the validator re-fetches and
    # sees WETH (immutable). The signals disagree, so nothing is
    # written.
    WEB_RESPONSES[SLOTS_ETH] = [
        (200, usds_slots_json()),
        (200, weth_slots_json()),
    ]
    WEB_RESPONSES[CODES_ETH] = [
        (200, usds_codes_json()),
        (200, usds_codes_json()),
    ]
    with pytest.raises(Exception):
        contract.check_contract(1, USDS)
    assert contract.get_stats()["total_entries"] == 0
    assert contract.get_stats()["check_count"] == 0


def test_validator_disagreement_on_admin_code_writes_nothing(oracle):
    contract, _ = oracle
    # Leader sees the BUSDC admin as an EOA (admin code "0x"); the
    # validator sees the same admin with code (a ProxyAdmin).
    # admin_is_eoa disagrees, so nothing is written.
    WEB_RESPONSES[SLOTS_BSC] = [
        (200, busdc_slots_json()),
        (200, busdc_slots_json()),
    ]
    WEB_RESPONSES[CODES_BSC] = [
        (200, busdc_codes_json()),
        (200, codes_json(SOME_CODE, SOME_CODE)),
    ]
    with pytest.raises(Exception):
        contract.check_contract(56, BUSDC)
    assert contract.get_stats()["total_entries"] == 0


# -- stats and listing ------------------------------------------------------


def test_stats_counters_and_list_entries(oracle):
    contract, _ = oracle
    mock_check_eth_usds()
    contract.check_contract(1, USDS)
    mock_check_eth_weth()
    contract.check_contract(1, WETH)
    mock_check_bsc_busdc()
    contract.check_contract(56, BUSDC)
    stats = contract.get_stats()
    assert stats["total_entries"] == 3
    assert stats["check_count"] == 3
    assert stats["upgradeable"] == 1
    assert stats["immutable"] == 1
    assert stats["upgradeable_eoa_admin"] == 1
    listed = contract.list_entries(0, 10)
    assert listed["total"] == 3
    assert len(listed["entries"]) == 3
    # Newest first.
    assert listed["entries"][0]["contract_address"] == BUSDC
    assert listed["entries"][2]["contract_address"] == USDS
    page = contract.list_entries(1, 1)
    assert len(page["entries"]) == 1
    assert page["entries"][0]["contract_address"] == WETH


def test_recheck_updates_counters(oracle):
    contract, _ = oracle
    mock_check_eth_usds()
    contract.check_contract(1, USDS)
    assert contract.get_stats()["upgradeable"] == 1
    contract.dispute_contract(1, USDS, "stale?")
    mock_check_eth_usds()
    contract.check_contract(1, USDS)
    stats = contract.get_stats()
    assert stats["upgradeable"] == 1
    assert stats["total_entries"] == 1
    assert stats["check_count"] == 2
    assert stats["total_disputes"] == 1
