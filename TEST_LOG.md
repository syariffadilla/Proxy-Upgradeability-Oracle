# Proxy Upgradeability Oracle — Test Log

## 2026-11-25 — STEP 0 feasibility (curl + glsim POST probe)

### curl: public RPCs and slot reads

Egress works (example.com 200). Public RPCs tried for Eth 1:

- `eth.llamarpc.com` — Cloudflare error 525, twice. Unusable.
- `ethereum.publicnode.com` — Cloudflare challenge page. Unusable.
- `rpc.ankr.com/eth` — needs an API key now. Unusable.
- `cloudflare-eth.com` — `eth_getStorageAt` returns -32603
  internal error. Unusable for slots.
- `rpc.mevblocker.io` — empty response. Unusable.
- `eth.public-rpc.com` — Ankr-backed, needs a key. Unusable.
- `api.mycryptoapi.com/eth` — Forbidden. Unusable.
- `ethereum.blockpi.network/v1/rpc/public` — empty response.
- `eth.drpc.org` — WORKS. Real block number, real `eth_getCode`,
  real `eth_getStorageAt`.
- `1rpc.io/eth` — serves state (returns real values) but its batch
  endpoint does not return a JSON list for a batch of 2. Not used.
- `eth-mainnet.public.blastapi.io` — WORKS for single calls and
  batch-of-2 `eth_getCode`.
- `bsc-dataseed.binance.org` — WORKS. Batch of 5 verified.
- `bsc-dataseed1.binance.org` — WORKS for batch-of-2 `eth_getCode`
  and batch-of-3 slots.
- `bsc.drpc.org` — public endpoint rate-limited during this build
  ("You reached Public endpoint rate limit"). Not used.

### The brief's USDC demo is WRONG (corrected)

USDC on Eth 1 (`0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48`) is a
proxy, but NOT an EIP-1967 proxy. Three independent endpoints
(dRPC, 1rpc, Blast) all returned `0x0` for its EIP-1967
implementation slot, and dRPC returned a NONZERO value for slot 0:
`0x000000000000000000000000fcb19e6a322b27c06842a71e8c725399f049ae3a`.
Centre's FiatTokenProxy stores the implementation in slot 0 (a
pre-EIP-1967 pattern). The brief's USDC demo was replaced by USDS.
USDC is documented as an honest limit in README.md.

### The brief's beacon slot had a typo (corrected)

The brief's beacon slot `0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d0`
is 63 hex chars (missing a `5`). The correct EIP-1967 beacon slot,
confirmed against the EIP-1967 text and OpenZeppelin's ERC1967Utils,
is `0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50`
(64 hex chars). The contract uses the corrected value.

### Demos verified live by curl (all values observed, not invented)

- USDS Eth `0xdC035D45d973E3EC169d2276DDab16f1e407384F`:
  impl `0x1923dfee706a8e78157416c29cbccfde7cdf4102`, admin 0,
  beacon 0. UPGRADEABLE (UUPS).
- Beacon proxy Eth `0x1C11E6c34Ab842Cd60BBDF0244ea963fC93eEE3A`
  (Arkham label "Proxy (EIP-1967 Beacon)"): impl 0, admin 0,
  beacon `0x0000000fa2f1205260e20aa54866bd017db59f7c`.
  UPGRADEABLE.
- BSC ERC1967Proxy `0x0d4c2d6c5c056db7ab964945228ddf90d64a868c`
  (BscScan source: OpenZeppelin ERC1967Proxy v5.0.0):
  impl `0x35c659b3f166de3ffe4c98e43be7e854b83a794d`, admin 0,
  beacon 0. UPGRADEABLE. (Unnamed contract; kept as the backup BSC
  demo. The named BSC demo is Binance-Peg USDC below.)
- Binance-Peg USDC BSC `0x8AC76a51cc950d9822D68b83fE1Ad97B32Cd580d`:
  impl `0xba5fe23f8a3a24bed3236f05f2fcf35fd0bf0b5c` (has code),
  admin `0xd2f93484f2d319194cba95c5171b18c1d8cfd6c4` with code `0x`,
  beacon 0. UPGRADEABLE_EOA_ADMIN.
- WETH Eth `0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2`: impl slot 0.
  IMMUTABLE.
- Uniswap V2 Factory Eth `0x5C69bEe701ef814a2B6a3EDD4B1652CB7cc5aA6f`:
  impl slot 0. IMMUTABLE.
- WBNB BSC `0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c`: impl 0,
  beacon 0. IMMUTABLE.
- BSC USDT `0x55d398326f99059fF775485246999027B3197955`: impl 0,
  admin 0. Not a proxy (correct negative).
- CAKE BSC: impl slot 0. Not a proxy (correct negative).
- Dead `0x0000000000000000000000000000000000000001`: code `0x`.
  UNCHECKED.
- Vitalik `0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045`: code
  `0xef01005a7fc11397e9a8ad41bf10bf13f22b0a63f96f6d` — an EIP-7702
  delegation prefix, NOT `0x`. An EIP-7702 delegated EOA reads as
  a contract admin; documented as an honest limit. (Two candidate
  addresses typed from memory — rETH, sUSDe, GHO, cbBTC, Aave V3
  Pool, USDP, frxETH — had wrong lengths and were rejected by the
  nodes with -32601/-32602; they were not retried because the
  EOA_ADMIN demo was already found via Binance-Peg USDC.)

### Batch support verified

- dRPC free: batch of 5 REJECTED ("Batch of more than 3 requests
  are not allowed on free plan"). Batch of 3 slots VERIFIED working.
- bsc-dataseed: batch of 5 VERIFIED working.
- Blast public API: batch of 2 `eth_getCode` VERIFIED working.
- bsc-dataseed1: batch of 2 `eth_getCode` and batch of 3 slots
  VERIFIED working.

Design consequence: one check is TWO batch POSTs (3 slots + 2
codes) to two pinned providers per chain. Batch items are matched
by `id`, never by position.

### glsim POST probe (STEP 0 gate)

Minimal probe contract (`scripts/step0_probe_contract.py`): one
write method POSTs `eth_getStorageAt` for the USDS implementation
slot to `https://eth.drpc.org` via `gl.nondet.web.post` and returns
the value; the validator re-runs it and must agree.

- First run: the write FINALIZED in 1.1s and returned
  `0x0000000000000000000000001923dfee706a8e78157416c29cbccfde7cdf4102`
  — the exact curl-verified value. My first `match` check compared
  the full 32-byte word against the 42-char address and reported
  FAIL; the bug was in the probe's comparison, not the fetch (the
  address is the low 20 bytes of the word). Fixed the comparison to
  use the last 40 hex chars.
- Second run (fresh glsim server, fixed probe): `match: True`,
  implementation `0x1923dfee706a8e78157416c29cbccfde7cdf4102`,
  FINALIZED in 1.0s. Probe contract address (local sim only):
  `0x1db7186cbbc96b245c5505c9b70594879e363aa7`.
- The saved `scripts/step0_probe_result.json` still carries
  `"ok": false` from the first (buggy-driver) run; the on-chain
  evidence in the same file (`get_last.match: true`) is what
  counts, and the driver comparison is fixed in source.

STEP 0 VERDICT: FEASIBLE. curl slot reads work on both chains, and
a GenVM validator can JSON-RPC POST and reach consensus on the
value. Build proceeded.

## 2026-11-25 — build + stub suite

- Built `contracts/proxy_upgradeability_logic.py` +
  `contracts/proxy_upgradeability_oracle.py` (pure functions
  byte-identical), `tests/` (conftest stub with POST support,
  test_logic, test_contract, test_contract_sync), `tests-direct/`
  (direct suite + real RPC batch fixtures), `pytest.ini`,
  `requirements.txt`, `scripts/glsim_live_test.py`, `README.md`.
- The stub `conftest.py` adds `gl.nondet.web.post` to the fake
  genlayer module. Responses are keyed by URL and consumed in
  order (leader fetch, validator re-fetch), which is how the
  disagreement tests change the source between the two fetches.
- First stub run: **72 passed, 4 failed** — all 4 were mixed-case
  checksummed demo constants in the tests vs the contract's
  lower-case normalization (batch bodies carry the lower-case
  address). Fixed by lower-casing the demo constants in
  `tests/conftest.py`. The uppercase-input test still passes
  (input `.upper()`, stored lower-case).
- After the fix: **76 passed, run twice** (0.12s / 0.13s).
  `python3 -m py_compile` on both contract files: OK.
- `test_contract_sync.py` includes `test_no_int_treemap_keys_e018_guard`,
  which fails the build if any `TreeMap` key is an int type again
  (the exact cause of the Token Safety rejection).

## 2026-11-25 — GenVM direct suite (real engine, mocked web)

- `gltest tests-direct -q` (SafeLink venv, SDK pinned v0.2.16) →
  **11 passed in 0.62s** (first run), **11 passed in 0.39s**
  (second run). Covers: deploy defaults (chains [1, 56], ttl
  1000), USDS real-body UPGRADEABLE + validator agrees, WETH
  real-body IMMUTABLE + agrees, beacon real-body UPGRADEABLE +
  agrees, Binance-Peg USDC real-body UPGRADEABLE_EOA_ADMIN +
  agrees, WBNB real-body IMMUTABLE + agrees, dead real-body writes
  nothing, validator disagrees when the body changes, 500 writes
  nothing, malformed body writes nothing, bad address rejected.
- Real RPC batch bodies saved at `tests-direct/fixtures/rpc-*.json`,
  fetched live 25 Nov 2026. Every fixture parses as a 3- or 2-item
  batch with a `result` on every item (verified by script at save
  time).

## 2026-11-25 — glsim LIVE consensus (two fresh-server runs)

Run 1 (fresh server, sanitized `no_proxy`): deployed at
`0x6fcd3e393ffd517f71c6133235a72ce1fb584580` (local sim only).
**7/7 checks passed, first try, no retries:**

- deploy_defaults PASS.
- USDS UPGRADEABLE (3.2s): impl
  `0x1923dfee706a8e78157416c29cbccfde7cdf4102`, admin 0, beacon 0.
- WETH IMMUTABLE (1.5s): all slots zero.
- Beacon UPGRADEABLE (3.6s): beacon
  `0x0000000fa2f1205260e20aa54866bd017db59f7c`.
- Binance-Peg USDC UPGRADEABLE_EOA_ADMIN (3.9s): impl
  `0xba5fe23f8a3a24bed3236f05f2fcf35fd0bf0b5c`, admin
  `0xd2f93484f2d319194cba95c5171b18c1d8cfd6c4`, admin_is_eoa 1.
- WBNB IMMUTABLE (1.1s): all slots zero.
- Dead UNCHECKED (1.3s): no verdict written.
- Final stats: check_count 5, total_entries 5, immutable 2,
  upgradeable 2, upgradeable_eoa_admin 1, disputes 0.

Run 2 (fresh server, same script): deployed at
`0xd677d641881b2b1cf148b8a7fc23f29cfced380f` (local sim only).
**7/7 checks passed again, first try, no retries** (USDS 2.2s,
WETH 1.0s, beacon 1.0s, BUSDC 2.2s, WBNB 0.9s, dead 0.2s).
Same final stats. The second run overwrote
`scripts/glsim_live_result.json`; both runs are recorded here.

## Still open (NOT done by this build — parent's steps)

- Studio deploy on stable Studionet + live runs there, GitHub repo
  (parent creates), Portal IC submission. No live-consensus run
  has happened yet outside glsim.
- The glsim `artifacts/` dir (gltest output) is build output only,
  not part of the submission.
