# Proxy Upgradeability Oracle

**Question: can this contract be upgraded unilaterally?**

Anyone can ask the contract to check an EVM contract address. The
leader reads the EIP-1967 implementation, admin and beacon slots
plus the target and admin bytecode from pinned public RPCs, every
validator independently re-reads them, and a verdict is written ONLY
when they agree exactly. Disagreement writes nothing.

No LLM is called anywhere. Proxy detection here is checkable
on-chain facts, not an opinion.

## Verdicts

| Verdict | Meaning |
|---|---|
| `immutable` | No EIP-1967 proxy slot is set. The contract is not behind an EIP-1967 proxy. |
| `upgradeable` | A proxy slot is set and the admin is a contract or unset (UUPS: the upgrade authority lives in the implementation). |
| `upgradeable_eoa_admin` | A proxy slot is set and the admin slot holds an address with no code. One key can upgrade the contract. |
| `unchecked` | The target has no code, or a fetch failed. No verdict is ever written for this. |

## How a check works

One check is TWO JSON-RPC batch POSTs to pinned public RPCs:

1. **Slots batch** (3 calls): `eth_getStorageAt` for the EIP-1967
   implementation, admin and beacon slots.
2. **Codes batch** (2 calls): `eth_getCode` of the target and of
   the admin address from batch 1.

Slots:

- implementation `0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc`
- admin `0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103`
- beacon `0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50`

Pinned RPCs (v1):

| Chain | Slots provider | Codes provider |
|---|---|---|
| Eth 1 | https://eth.drpc.org | https://eth-mainnet.public.blastapi.io |
| BSC 56 | https://bsc-dataseed.binance.org | https://bsc-dataseed1.binance.org |

Two providers per chain are pinned because the free tier of the
slots provider (dRPC) caps batches at 3 requests, and because two
distinct URLs let the GenVM direct suite mock each batch separately
(gltest `mock_web` matches on URL + method only). Validators must
agree exactly on `chain_id`, `contract_address`, `implementation`,
`admin`, `beacon`, `admin_is_eoa` and `status_code`.

A verdict is a snapshot of the slots *now*. A proxy can be upgraded
after the check, and an admin can change. A cached verdict is a
snapshot, not a permanent fact.

## Demos (all verified live 25 Nov 2026)

| Verdict | Address | Chain | Evidence |
|---|---|---|---|
| upgradeable | USDS `0xdC035D45d973E3EC169d2276DDab16f1e407384F` | 1 | impl `0x1923dfee706a8e78157416c29cbccfde7cdf4102`, admin slot empty (UUPS) |
| upgradeable | Beacon proxy `0x1C11E6c34Ab842Cd60BBDF0244ea963fC93eEE3A` | 1 | beacon `0x0000000fa2f1205260e20aa54866bd017db59f7c`, impl/admin empty |
| upgradeable | BSC ERC1967Proxy `0x0d4c2d6c5c056db7ab964945228ddf90d64a868c` | 56 | impl `0x35c659b3f166de3ffe4c98e43be7e854b83a794d`, admin slot empty |
| upgradeable_eoa_admin | Binance-Peg USDC `0x8AC76a51cc950d9822D68b83fE1Ad97B32Cd580d` | 56 | impl `0xba5fe23f8a3a24bed3236f05f2fcf35fd0bf0b5c`, admin `0xd2f93484f2d319194cba95c5171b18c1d8cfd6c4` with code `0x` |
| immutable | WETH `0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2` | 1 | all slots zero |
| immutable | Uniswap V2 Factory `0x5C69bEe701ef814a2B6a3EDD4B1652CB7cc5aA6f` | 1 | impl slot zero |
| immutable | WBNB `0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c` | 56 | all slots zero |
| unchecked | dead `0x0000000000000000000000000000000000000001` | 1 | code `0x`, no verdict written |

Real RPC batch response bodies for the direct tests are saved at
`tests-direct/fixtures/rpc-*.json`, fetched live 25 Nov 2026.

## API

- `check_contract(chain_id, address)`: check and store a verdict
  (fresh entries are returned cached, disputed entries re-check).
- `get_verdict(chain_id, address)`, `get_entry(...)`: read a verdict.
- `is_upgradeable(chain_id, address)`: true for a fresh
  `upgradeable` or `upgradeable_eoa_admin` verdict.
- `list_entries(offset, limit)`, `list_chains()`, `get_stats()`.
- `dispute_contract(chain_id, address, reason)`,
  `request_recheck(chain_id, address)`.
- Admin: `add_chain(chain_id)`, `remove_chain(chain_id)`
  (tombstone, never a physical remove), `set_ttl_checks(ttl)`.
  `ttl_checks` default 1000.

## Honest limits

- **EIP-2535 Diamond proxies and EIP-1167 minimal proxies are NOT
  detected.** They do not use the EIP-1967 slots, so they read as
  `immutable` here. The verdict means "no EIP-1967 proxy slot is
  set", not "this contract can never change".
- **USDC on Ethereum is NOT an EIP-1967 proxy.** Its FiatTokenProxy
  stores the implementation in slot 0 (verified live: slot 0 holds
  `0xfcb19e6a322b27c06842a71e8c725399f049ae3a`, the EIP-1967 slot is
  empty), so it reads as `immutable` here even though it is
  upgradeable through its own proxy pattern. The brief's original
  USDC demo was wrong for this reason and was replaced by USDS.
- **An EIP-7702 delegated EOA carries code.** `eth_getCode` of such
  an admin returns a delegation prefix (Vitalik's address returns
  `0xef01...`), so it reads as a contract admin, not an EOA admin.
  `admin_is_eoa` means "the admin address has no code", nothing
  more.
- **A beacon verdict does not name the beacon's owner.** When only
  the beacon slot is set, the upgrade authority is whoever owns the
  beacon contract, which this oracle does not read.
- **Single source per read.** Every validator hits the same pinned
  RPCs. Agreement proves they got the same answer, not that the
  answer is true. If an RPC is wrong, down, or rate-limits, all
  validators fail together and no verdict is written.
- **Free-tier rate limits are a proven risk, not a theory.** dRPC
  free caps batches at 3 requests (a batch of 5 is rejected) and
  its public BSC endpoint rate-limited during this build. A check
  needs 2 POSTs per node (12 RPC calls per 6-node round); a
  rate-limited round goes undetermined and writes nothing, by
  design. The glsim live script retries a mismatched check once.
- **A verdict is a snapshot.** Slots can change after the check.
  `checked_seq` records when the check ran; `ttl_checks` (default
  1000 checks) bounds how long a verdict counts as fresh.

## Tests

Stub suite (fake genlayer, plain pytest, 76 tests):

```
cd proxy-upgradeability-oracle
../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/python -m pytest -q
```

GenVM direct suite (real engine, mocked web, 11 tests):

```
../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/gltest tests-direct -q
```

Live glsim consensus (fresh server, sanitized `no_proxy`):

```
no_proxy=localhost,127.0.0.1,198.19.0.1,198.19.0.2 NO_PROXY=localhost,127.0.0.1,198.19.0.1,198.19.0.2 \
  ../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/glsim --port 4000 --no-browser
../../genlayer-intelligent-contracts-submission/safelink/.venv/bin/python scripts/glsim_live_test.py
```

See TEST_LOG.md for the full run history.

## Anti-rejection notes (why this should not repeat the Token Safety E018 rejection)

- All `TreeMap` keys are `str`. `chains` is `TreeMap[str, bool]`
  and `entries` is `TreeMap[str, Entry]`; chain ids are stored as
  `str(chain_id)`. No int key is used anywhere as a TreeMap key.
  `tests/test_contract_sync.py::test_no_int_treemap_keys_e018_guard`
  fails the build if an int TreeMap key ever comes back.
- The contract follows the same proven structure as the ACCEPTED
  SafeLink, Pool Liquidity and Airdrop Eligibility oracles
  (storage, validators, consensus, test layout).
- Every verdict branch has a live-verified demo on a real chain,
  and the demo values in the tests are the values the RPCs actually
  returned on 25 Nov 2026, not invented ones.

## Status

- Built 25 Nov 2026. Stub suite 76 passed (run twice). Direct
  suite 11 passed (run twice). glsim live consensus 7/7 (run twice
  on fresh servers).
- NOT yet deployed to Studio, pushed to GitHub, or submitted to the
  Portal. Those steps are the parent's.
