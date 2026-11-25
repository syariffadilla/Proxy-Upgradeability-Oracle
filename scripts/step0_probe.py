"""STEP 0 glsim driver: deploy RpcPostProbe to a fresh local glsim
server and run one live consensus round (leader + validators POST
eth_getStorageAt to https://eth.drpc.org, no mocks).

Run with SafeLink's venv, while a FRESH glsim server is up on :4000
with sanitized no_proxy/NO_PROXY:
    no_proxy=localhost,127.0.0.1,198.19.0.1,198.19.0.2 NO_PROXY=localhost,127.0.0.1,198.19.0.1,198.19.0.2 \
      ../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/glsim --port 4000 --no-browser
    ../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/python scripts/step0_probe.py

Writes scripts/step0_probe_result.json. Exit 0 only if the probe
returns the curl-verified implementation address.
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(
    0,
    str(
        ROOT.parent.parent
        / "genlayer-intelligent-contracts-submission"
        / "safelink"
        / ".venv"
        / "lib"
        / "python3.12"
        / "site-packages"
    ),
)

from genlayer_py import create_account, create_client
from genlayer_py.chains import localnet
from genlayer_py.types import TransactionStatus

CONTRACT_PATH = ROOT / "scripts" / "step0_probe_contract.py"
EXPECTED = "0x1923dfee706a8e78157416c29cbccfde7cdf4102"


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
        print(f"fund_account parse quirk (ignored): {exc}")
    print("funded admin")

    code = CONTRACT_PATH.read_text()
    t0 = time.time()
    tx_hash = client.deploy_contract(code=code, account=admin)
    receipt = wait(client, tx_hash, "deploy")
    address = extract_address(receipt)
    if not address:
        raise SystemExit(
            f"deploy receipt has no contract address: {json.dumps(receipt, default=str)[:1500]}"
        )
    print(f"deployed at {address} in {time.time() - t0:.1f}s")

    t0 = time.time()
    tx = client.write_contract(
        address=address, function_name="probe_storage", account=admin, args=[]
    )
    wait(client, tx, "probe_storage")
    dt = round(time.time() - t0, 1)
    print(f"probe_storage write took {dt}s")
    result = client.read_contract(
        address=address, function_name="get_last", account=admin, args=[]
    )
    print(f"get_last: {result}")

    ok = (
        isinstance(result, dict)
        and result.get("match") is True
        and result.get("implementation", "").lower() == EXPECTED.lower()
    )
    print(f"STEP 0 POST probe: {'PASS' if ok else 'FAIL'}")

    out = ROOT / "scripts" / "step0_probe_result.json"
    payload = {
        "contract_address": address,
        "seconds": dt,
        "get_last": result,
        "ok": bool(ok),
    }
    out.write_text(json.dumps(payload, indent=2, default=str))
    print(f"results -> {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
