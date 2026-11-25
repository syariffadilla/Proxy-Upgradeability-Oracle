"""Sync guard: the pure functions in
contracts/proxy_upgradeability_oracle.py must stay byte-identical
(AST-identical) to contracts/proxy_upgradeability_logic.py.

The contract is self-contained because a single-file GenLayer contract
cannot import a sibling module on-chain, so the logic is duplicated.
If this test fails, copy the changed function from
proxy_upgradeability_logic.py into proxy_upgradeability_oracle.py (or
vice versa) and re-run.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGIC = ROOT / "contracts" / "proxy_upgradeability_logic.py"
CONTRACT = ROOT / "contracts" / "proxy_upgradeability_oracle.py"

PURE_FUNCTIONS = [
    "normalize_contract_address",
    "validate_chain_id",
    "rpc_urls",
    "slots_batch_body",
    "codes_batch_body",
    "extract_address",
    "_parse_batch",
    "derive_signals",
    "verdict_from_signals",
]


def _functions(path):
    tree = ast.parse(path.read_text())
    return {
        node.name: ast.dump(node)
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def test_pure_functions_in_sync():
    logic_fns = _functions(LOGIC)
    contract_fns = _functions(CONTRACT)
    for name in PURE_FUNCTIONS:
        assert name in logic_fns, (
            f"{name} missing from proxy_upgradeability_logic.py"
        )
        assert name in contract_fns, (
            f"{name} missing from proxy_upgradeability_oracle.py"
        )
        assert logic_fns[name] == contract_fns[name], (
            f"{name} drifted between proxy_upgradeability_logic.py and "
            "proxy_upgradeability_oracle.py — copy the change across "
            "and re-run"
        )


def test_contract_header_pins_stable_runner():
    first_line = CONTRACT.read_text().splitlines()[0]
    assert first_line == (
        '# { "Depends": "py-genlayer:'
        "1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6"
        '" }'
    )
    assert "py-genlayer:test" not in CONTRACT.read_text()
    assert "py-genlayer:latest" not in CONTRACT.read_text()


def test_no_llm_calls_in_contract():
    text = CONTRACT.read_text()
    assert "exec_prompt" not in text
    assert "nondet.llm" not in text


def test_no_bare_gl_user_error():
    # 15 Nov 2026 (Oracle): gl.UserError does not exist in SDK
    # v0.2.5/v0.2.16 — it lives in genlayer.gl.vm only. The contract
    # must import UserError from there, never use gl.UserError.
    text = CONTRACT.read_text()
    assert "gl.UserError" not in text
    assert "from genlayer.gl.vm import UserError" in text


def test_no_int_treemap_keys_e018_guard():
    # 23 Nov 2026: the Token Safety Oracle submission was REJECTED
    # because its `chains` storage map used a u64 TreeMap key (GenVM
    # lint E018). This test fails the build if any TreeMap key in
    # this contract is an int type again.
    text = CONTRACT.read_text()
    assert "TreeMap[u64" not in text
    assert "TreeMap[int" not in text
    assert "TreeMap[u32" not in text
    assert "TreeMap[u256" not in text
    assert "chains: TreeMap[str, bool]" in text
    assert "entries: TreeMap[str, Entry]" in text
