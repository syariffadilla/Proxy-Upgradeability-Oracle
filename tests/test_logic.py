"""Pure-logic tests: no GenLayer stub needed, plain pytest."""

import json

import pytest

from proxy_upgradeability_logic import (
    ADMIN_SLOT,
    BEACON_SLOT,
    IMPL_SLOT,
    codes_batch_body,
    derive_signals,
    extract_address,
    normalize_contract_address,
    rpc_urls,
    slots_batch_body,
    validate_chain_id,
    verdict_from_signals,
    _parse_batch,
)
from conftest import (
    BEACON_PROXY,
    BEACON_PROXY_BEACON,
    BUSDC,
    BUSDC_ADMIN,
    BUSDC_IMPL,
    CODES_BSC,
    CODES_ETH,
    DEAD,
    SLOTS_BSC,
    SLOTS_ETH,
    SOME_CODE,
    USDS,
    USDS_IMPL,
    WBNB,
    WETH,
    ZERO_ADDRESS,
    beacon_codes_json,
    beacon_slots_json,
    busdc_codes_json,
    busdc_slots_json,
    codes_json,
    dead_codes_json,
    dead_slots_json,
    slots_json,
    usds_codes_json,
    usds_slots_json,
    weth_codes_json,
    weth_slots_json,
    wbnb_codes_json,
    wbnb_slots_json,
)


# -- normalize_contract_address -------------------------------------------


def test_normalize_contract_address_lowercases_and_accepts():
    assert (
        normalize_contract_address(
            "0xBB4CDB9CBD36B01BD1CBAEBF2DE08D9173BC095C"
        )
        == WBNB
    )


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "0x123",
        "bb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c",
        "0x" + "zz" * 20,
        "0x" + "ab" * 19,
        "0x" + "ab" * 21,
        123,
    ],
)
def test_normalize_contract_address_rejects(bad):
    with pytest.raises(ValueError):
        normalize_contract_address(bad)


# -- validate_chain_id ------------------------------------------------------


def test_validate_chain_id_allowlists():
    assert validate_chain_id(1) == 1
    assert validate_chain_id(56) == 56


@pytest.mark.parametrize(
    "bad", [0, 137, 8453, 42161, -1, "56", 56.0, True, None]
)
def test_validate_chain_id_rejects(bad):
    with pytest.raises(ValueError):
        validate_chain_id(bad)


# -- rpc_urls ---------------------------------------------------------------


def test_rpc_urls_pinned_per_chain():
    assert rpc_urls(1) == (
        "https://eth.drpc.org",
        "https://eth-mainnet.public.blastapi.io",
    )
    assert rpc_urls(56) == (
        "https://bsc-dataseed.binance.org",
        "https://bsc-dataseed1.binance.org",
    )


def test_rpc_urls_rejects_unknown_chain():
    with pytest.raises(ValueError):
        rpc_urls(8453)


# -- batch bodies -----------------------------------------------------------


def test_slots_batch_body_structure():
    body = slots_batch_body(USDS)
    data = json.loads(body)
    assert len(data) == 3
    assert [item["id"] for item in data] == [1, 2, 3]
    assert all(
        item["method"] == "eth_getStorageAt" for item in data
    )
    assert data[0]["params"] == [USDS, IMPL_SLOT, "latest"]
    assert data[1]["params"] == [USDS, ADMIN_SLOT, "latest"]
    assert data[2]["params"] == [USDS, BEACON_SLOT, "latest"]


def test_codes_batch_body_structure():
    body = codes_batch_body(USDS, ZERO_ADDRESS)
    data = json.loads(body)
    assert len(data) == 2
    assert [item["id"] for item in data] == [1, 2]
    assert all(item["method"] == "eth_getCode" for item in data)
    assert data[0]["params"] == [USDS, "latest"]
    assert data[1]["params"] == [ZERO_ADDRESS, "latest"]


def test_batch_bodies_reject_bad_address():
    with pytest.raises(ValueError):
        slots_batch_body("not-an-address")
    with pytest.raises(ValueError):
        codes_batch_body(USDS, "not-an-address")


# -- extract_address --------------------------------------------------------


def test_extract_address_zero_word():
    assert extract_address("0x" + "0" * 64) == ZERO_ADDRESS


def test_extract_address_impl_word():
    word = "0x" + "0" * 24 + USDS_IMPL[2:]
    assert extract_address(word) == USDS_IMPL


def test_extract_address_rejects_bad_words():
    assert extract_address("0x1234") == ""
    assert extract_address("0x" + "zz" * 32) == ""
    assert extract_address("0x" + "0" * 63) == ""
    assert extract_address("0x" + "0" * 65) == ""
    assert extract_address(None) == ""
    assert extract_address(123) == ""


# -- _parse_batch -----------------------------------------------------------


def test_parse_batch_matches_by_id_not_position():
    body = json.dumps(
        [
            {"jsonrpc": "2.0", "id": 3, "result": "0xcc"},
            {"jsonrpc": "2.0", "id": 1, "result": "0xaa"},
            {"jsonrpc": "2.0", "id": 2, "result": "0xbb"},
        ]
    )
    assert _parse_batch(body) == {1: "0xaa", 2: "0xbb", 3: "0xcc"}


@pytest.mark.parametrize(
    "bad",
    [
        "{not json",
        json.dumps({"jsonrpc": "2.0", "result": "0xaa"}),
        json.dumps([]),
        json.dumps(["0xaa"]),
        json.dumps([{"jsonrpc": "2.0", "id": 1}]),
        json.dumps(
            [{"jsonrpc": "2.0", "id": 1, "result": 123}]
        ),
        json.dumps(
            [
                {"jsonrpc": "2.0", "id": 1, "result": "0xaa"},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "error": {"code": -32000, "message": "nope"},
                },
            ]
        ),
        json.dumps([{"jsonrpc": "2.0", "result": "0xaa"}]),
    ],
)
def test_parse_batch_rejects_bad_bodies(bad):
    assert _parse_batch(bad) is None


# -- derive_signals ---------------------------------------------------------


def _derive(chain, address, slots_body, codes_body, slots_url, codes_url):
    return derive_signals(
        chain,
        address,
        slots_url,
        codes_url,
        200,
        slots_body,
        200,
        codes_body,
    )


def test_derive_usds_upgradeable_uups():
    sig = _derive(
        1, USDS, usds_slots_json(), usds_codes_json(), SLOTS_ETH, CODES_ETH
    )
    assert sig["parse_ok"] is True
    assert sig["implementation"] == USDS_IMPL
    assert sig["admin"] == ZERO_ADDRESS
    assert sig["beacon"] == ZERO_ADDRESS
    assert sig["admin_is_eoa"] == ""
    assert sig["target_has_code"] == "1"
    assert verdict_from_signals(sig) == "upgradeable"


def test_derive_weth_immutable():
    sig = _derive(
        1, WETH, weth_slots_json(), weth_codes_json(), SLOTS_ETH, CODES_ETH
    )
    assert sig["parse_ok"] is True
    assert sig["implementation"] == ZERO_ADDRESS
    assert sig["beacon"] == ZERO_ADDRESS
    assert verdict_from_signals(sig) == "immutable"


def test_derive_busdc_eoa_admin():
    sig = _derive(
        56,
        BUSDC,
        busdc_slots_json(),
        busdc_codes_json(),
        SLOTS_BSC,
        CODES_BSC,
    )
    assert sig["parse_ok"] is True
    assert sig["implementation"] == BUSDC_IMPL
    assert sig["admin"] == BUSDC_ADMIN
    assert sig["admin_is_eoa"] == "1"
    assert verdict_from_signals(sig) == "upgradeable_eoa_admin"


def test_derive_beacon_proxy_upgradeable():
    sig = _derive(
        1,
        BEACON_PROXY,
        beacon_slots_json(),
        beacon_codes_json(),
        SLOTS_ETH,
        CODES_ETH,
    )
    assert sig["parse_ok"] is True
    assert sig["implementation"] == ZERO_ADDRESS
    assert sig["beacon"] == BEACON_PROXY_BEACON
    assert verdict_from_signals(sig) == "upgradeable"


def test_derive_wbnb_immutable():
    sig = _derive(
        56, WBNB, wbnb_slots_json(), wbnb_codes_json(), SLOTS_BSC, CODES_BSC
    )
    assert sig["parse_ok"] is True
    assert verdict_from_signals(sig) == "immutable"


def test_derive_dead_address_no_code_unchecked():
    sig = _derive(
        1, DEAD, dead_slots_json(), dead_codes_json(), SLOTS_ETH, CODES_ETH
    )
    assert sig["parse_ok"] is False
    assert sig["target_has_code"] == "0"
    assert verdict_from_signals(sig) == "unchecked"


def test_derive_admin_contract_not_eoa():
    # Same slots as BUSDC, but the admin address returns code: the
    # admin is a contract (e.g. a ProxyAdmin), so the verdict is
    # plain upgradeable, not eoa_admin.
    sig = _derive(
        56,
        BUSDC,
        busdc_slots_json(),
        codes_json(SOME_CODE, SOME_CODE),
        SLOTS_BSC,
        CODES_BSC,
    )
    assert sig["parse_ok"] is True
    assert sig["admin_is_eoa"] == "0"
    assert verdict_from_signals(sig) == "upgradeable"


def test_derive_non_200_unchecked():
    sig = derive_signals(
        1,
        USDS,
        SLOTS_ETH,
        CODES_ETH,
        500,
        usds_slots_json(),
        200,
        usds_codes_json(),
    )
    assert sig["parse_ok"] is False
    sig = derive_signals(
        1,
        USDS,
        SLOTS_ETH,
        CODES_ETH,
        200,
        usds_slots_json(),
        429,
        usds_codes_json(),
    )
    assert sig["parse_ok"] is False


def test_derive_bad_batch_unchecked():
    sig = _derive(
        1, USDS, "{not json", usds_codes_json(), SLOTS_ETH, CODES_ETH
    )
    assert sig["parse_ok"] is False
    sig = _derive(
        1, USDS, usds_slots_json(), "{not json", SLOTS_ETH, CODES_ETH
    )
    assert sig["parse_ok"] is False


def test_derive_error_item_unchecked():
    err = json.dumps(
        [
            {"jsonrpc": "2.0", "id": 1, "result": "0x" + "0" * 64},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "error": {"code": 15, "message": "rate limited"},
            },
            {"jsonrpc": "2.0", "id": 3, "result": "0x" + "0" * 64},
        ]
    )
    sig = _derive(1, USDS, err, usds_codes_json(), SLOTS_ETH, CODES_ETH)
    assert sig["parse_ok"] is False


def test_derive_missing_batch_id_unchecked():
    short = json.dumps(
        [
            {"jsonrpc": "2.0", "id": 1, "result": "0x" + "0" * 64},
            {"jsonrpc": "2.0", "id": 2, "result": "0x" + "0" * 64},
        ]
    )
    sig = _derive(1, USDS, short, usds_codes_json(), SLOTS_ETH, CODES_ETH)
    assert sig["parse_ok"] is False


# -- verdict_from_signals ---------------------------------------------------


def test_verdict_rule_matrix():
    base = {
        "parse_ok": True,
        "implementation": ZERO_ADDRESS,
        "beacon": ZERO_ADDRESS,
        "admin_is_eoa": "",
    }
    assert verdict_from_signals(base) == "immutable"
    assert (
        verdict_from_signals({**base, "implementation": USDS_IMPL})
        == "upgradeable"
    )
    assert (
        verdict_from_signals(
            {**base, "beacon": BEACON_PROXY_BEACON}
        )
        == "upgradeable"
    )
    assert (
        verdict_from_signals(
            {
                **base,
                "implementation": BUSDC_IMPL,
                "admin_is_eoa": "1",
            }
        )
        == "upgradeable_eoa_admin"
    )
    assert (
        verdict_from_signals(
            {**base, "beacon": BEACON_PROXY_BEACON, "admin_is_eoa": "1"}
        )
        == "upgradeable_eoa_admin"
    )
    assert (
        verdict_from_signals({**base, "parse_ok": False}) == "unchecked"
    )
