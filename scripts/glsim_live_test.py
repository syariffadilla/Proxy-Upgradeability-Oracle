"""Live GenVM test on glsim: deploy the Proxy Upgradeability Oracle
to a local 5-validator GenLayer network and run real consensus checks
against the LIVE pinned RPCs (no mocks anywhere).

Run with SafeLink's venv, while glsim is up on :4000 (FRESH server —
one deploy per glsim server process, see Token Safety TEST_LOG):
    no_proxy=localhost,127.0.0.1,198.19.0.1,198.19.0.2 NO_PROXY=localhost,127.0.0.1,198.19.0.1,198.19.0.2 \
      ../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/glsim --port 4000 --no-browser
    ../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/python scripts/glsim_live_test.py

Writes results to scripts/glsim_live_result.json (timings included).
Each consensus round makes the leader AND every validator POST the
two JSON-RPC batches independently (slots batch to the slots
provider, codes batch to the codes provider).

A check that comes back wrong is retried once after 5s: the free
public RPCs rate-limit under 6-node bursts (Token Safety hit the
same transient failure once on GoPlus), and a retry distinguishes a
transient limit from a contract bug.
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(
    0,
    str(ROOT.parent.parent / "genlayer-intelligent-contracts-submission" / "safelink" / ".venv" / "lib" / "python3.12" / "site-packages"),
)

from genlayer_py import create_account, create_client
from genlayer_py.chains import localnet
from genlayer_py.types import TransactionStatus

CONTRACT_PATH = ROOT / "contracts" / "proxy_upgradeability_oracle.py"

# Pinned live demos (all slot/code values verified by curl 25 Nov 2026).
USDS_ETH = "0xdc035d45d973e3ec169d2276ddab16f1e407384f"  # UPGRADEABLE (UUPS)
WETH_ETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"  # IMMUTABLE
BEACON_ETH = "0x1c11e6c34ab842cd60bbdf0244ea963fc93eee3a"  # UPGRADEABLE (beacon)
BUSDC_BSC = "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d"  # UPGRADEABLE_EOA_ADMIN
WBNB_BSC = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"  # IMMUTABLE
DEAD_ETH = "0x0000000000000000000000000000000000000001"  # UNCHECKED (no code)

RESULTS = {"checks": []}


def record(name, ok, detail, seconds=None):
    RESULTS["checks"].append(
        {"name": name, "ok": bool(ok), "detail": detail, "seconds": seconds}
    )
    print(f"[{'PASS' if ok else 'FAIL'}] {name} ({seconds}s)" if seconds is not None else f"[{'PASS' if ok else 'FAIL'}] {name}")
    print(f"    {detail}")


def wait(client, tx_hash, label):
    receipt = client.wait_for_transaction_receipt(
        transaction_hash=tx_hash,
        status=TransactionStatus.ACCEPTED,
        interval=2,
        retries=120,
        full_transaction=True,
    )
    print(f"    {label} receipt status: {receipt.get('status')} ({receipt.get('status_name')})")
    return receipt


def extract_address(receipt):
    for path in (
        ("tx_data_decoded", "contract_address"),
        ("data", "contract_address"),
    ):
        node = receipt.get(path[0]) or {}
        if isinstance(node, dict) and node.get(path[1]):
            return node[path[1]]
    if receipt.get("contract_address"):
        return receipt["contract_address"]
    return None


def main():
    admin = create_account()
    print(f"admin: {admin.address}")
    client = create_client(chain=localnet, account=admin)
    try:
        client.fund_account(admin.address, 10**21)
    except Exception as exc:
        # genlayer-py 0.16.3 mis-parses the sim_fundAccount reply
        # (expects a tx hash, gets {"balance": ...}) — the funding
        # itself lands server-side; continue.
        print(f"fund_account parse quirk (ignored): {exc}")
    print("funded admin")

    code = CONTRACT_PATH.read_text()
    t0 = time.time()
    tx_hash = client.deploy_contract(code=code, account=admin)
    receipt = wait(client, tx_hash, "deploy")
    address = extract_address(receipt)
    if not address:
        raise SystemExit(f"deploy receipt has no contract address: {json.dumps(receipt, default=str)[:1500]}")
    RESULTS["contract_address"] = address
    print(f"deployed at {address} in {time.time() - t0:.1f}s")

    def write(fn, *args):
        t0 = time.time()
        tx = client.write_contract(
            address=address, function_name=fn, account=admin, args=list(args)
        )
        wait(client, tx, fn)
        return time.time() - t0

    def read(fn, *args):
        return client.read_contract(
            address=address, function_name=fn, account=admin, args=list(args)
        )

    # --- deploy defaults ---
    stats = read("get_stats")
    record(
        "deploy_defaults",
        stats.get("check_count") == 0 and stats.get("total_entries") == 0,
        f"stats={stats}",
    )

    def live_check(name, chain, target, expect):
        """One live verdict check, retried once after 5s on mismatch."""
        dt = write("check_contract", chain, target)
        got = read("get_verdict", chain, target)
        detail = (
            f"verdict={got.get('verdict')} impl={got.get('implementation')} "
            f"admin={got.get('admin')} beacon={got.get('beacon')} "
            f"admin_is_eoa={got.get('admin_is_eoa')}"
        )
        if got.get("verdict") == expect:
            record("live_" + name, True, detail, round(dt, 1))
            return
        print(f"    first attempt mismatch, retrying once after 5s...")
        time.sleep(5)
        dt2 = write("check_contract", chain, target)
        got = read("get_verdict", chain, target)
        detail = (
            f"verdict={got.get('verdict')} impl={got.get('implementation')} "
            f"admin={got.get('admin')} beacon={got.get('beacon')} "
            f"admin_is_eoa={got.get('admin_is_eoa')} (after retry)"
        )
        record(
            "live_" + name,
            got.get("verdict") == expect,
            detail,
            round(dt + dt2, 1),
        )

    live_check("usds_upgradeable", 1, USDS_ETH, "upgradeable")
    live_check("weth_immutable", 1, WETH_ETH, "immutable")
    live_check("beacon_upgradeable", 1, BEACON_ETH, "upgradeable")
    live_check("busdc_eoa_admin", 56, BUSDC_BSC, "upgradeable_eoa_admin")
    live_check("wbnb_immutable", 56, WBNB_BSC, "immutable")
    live_check("dead_unchecked", 1, DEAD_ETH, "unchecked")

    stats = read("get_stats")
    RESULTS["stats"] = stats
    print(f"stats: {stats}")

    out = ROOT / "scripts" / "glsim_live_result.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(RESULTS, indent=2))
    print(f"results -> {out}")
    failed = [c for c in RESULTS["checks"] if not c["ok"]]
    print(f"{len(RESULTS['checks']) - len(failed)}/{len(RESULTS['checks'])} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
