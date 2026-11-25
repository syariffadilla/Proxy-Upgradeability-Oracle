# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }

"""STEP 0 feasibility probe (throwaway, NOT the oracle): can a GenVM
validator JSON-RPC POST eth_getStorageAt to a public RPC and agree on
the result?

Reads the EIP-1967 implementation slot of USDS on Eth 1 via
https://eth.drpc.org. curl verified 25 Nov 2026 that the slot holds
0x1923dfee706a8e78157416c29cbccfde7cdf4102. If the leader and the
validators cannot agree on that value through gl.nondet.web.post,
the Proxy Oracle is infeasible and the build stops here.
"""

import json

from genlayer import *
from genlayer.gl.vm import UserError

RPC_URL = "https://eth.drpc.org"
USDS = "0xdC035D45d973E3EC169d2276DDab16f1e407384F"
IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
EXPECTED_IMPL = "0x1923dfee706a8e78157416c29cbccfde7cdf4102"


@allow_storage
class RpcPostProbe(gl.Contract):
    probes: u64
    last_result: str

    def __init__(self):
        self.probes = 0
        self.last_result = ""

    @gl.public.write
    def probe_storage(self) -> dict:
        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "eth_getStorageAt",
                "params": [USDS, IMPL_SLOT, "latest"],
            }
        )

        def leader_fn():
            response = gl.nondet.web.post(RPC_URL, body=body)
            if response.status != 200:
                raise UserError(
                    "probe: RPC status " + str(response.status)
                )
            raw = response.body or b""
            if isinstance(raw, bytes):
                text = raw.decode("utf-8", "ignore")
            else:
                text = str(raw)
            try:
                data = json.loads(text)
            except (ValueError, TypeError):
                raise UserError("probe: unparseable RPC response")
            result = data.get("result")
            if (
                not isinstance(result, str)
                or len(result) != 66
                or not result.startswith("0x")
            ):
                raise UserError("probe: bad storage result: " + str(result)[:80])
            return {"storage": result, "status_code": str(response.status)}

        def validator_fn(leaders_res):
            if not isinstance(leaders_res, gl.vm.Return):
                return False
            mine = leader_fn()
            leader = leaders_res.calldata
            return mine.get("storage") == leader.get("storage")

        signals = gl.vm.run_nondet_unsafe(leader_fn, validator_fn)
        self.probes += 1
        self.last_result = signals["storage"]
        # The storage word is 32 bytes; the address is its low 20
        # bytes (last 40 hex chars). Compare those, not the full word.
        impl = signals["storage"][-40:].lower()
        return {
            "probes": self.probes,
            "storage": signals["storage"],
            "implementation": "0x" + impl,
            "expected": EXPECTED_IMPL,
            "match": impl == EXPECTED_IMPL[2:].lower(),
        }

    @gl.public.view
    def get_last(self) -> dict:
        impl = self.last_result[-40:].lower() if self.last_result else ""
        return {
            "probes": self.probes,
            "storage": self.last_result,
            "implementation": "0x" + impl if impl else "",
            "expected": EXPECTED_IMPL,
            "match": bool(impl) and impl == EXPECTED_IMPL[2:].lower(),
        }
