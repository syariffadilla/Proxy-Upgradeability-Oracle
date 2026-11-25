# Portal submission draft: Proxy Upgradeability Oracle

Category: Builder > Intelligent Contracts

## Title

Proxy Upgradeability Oracle: can one key upgrade this contract

## Description

Check if a contract can be upgraded by one key. The contract reads
the EIP-1967 implementation, admin and beacon slots plus the target
and admin bytecode from public RPCs. Validators fetch the same slots
and must agree exactly before a verdict is written. Verdicts are
immutable, upgradeable, or upgradeable with an EOA admin. A target
with no code gets no verdict. Demos: USDS on Ethereum is
upgradeable. Binance-Peg USDC on BSC has an EOA admin. WETH and
WBNB are immutable. Diamond proxies and minimal proxies are not
detected, since they do not use EIP-1967 slots. USDC on Ethereum
also reads as immutable here, because its proxy stores the
implementation in slot 0. A verdict is a snapshot of the slots now,
not a promise for later.

## Evidence

1. Explorer contract URL (Studio deploy, chain 61999): https://explorer-studio.genlayer.com/address/0xd9664C8310C91dB6BBC82391fc1d503867B3ea6A
2. GitHub repo URL: https://github.com/syariffadilla/Proxy-Upgradeability-Oracle (push pending, commit TBD)
3. Live runs (all FINALIZED, check_contract + get_verdict): USDS UPGRADEABLE tx 0x9f3829e155883f3747a486c546978885b808670aa831790c948d433d6fb392a6; WETH IMMUTABLE tx 0xd66aa455ed0c07350def2b0cba813d0d783ebf9d1b853781e0245a0d1aadc600; beacon proxy UPGRADEABLE tx 0x84831c415fde2ed3c169032bcae6a8b1fb4fe52c4315c13cf88f42020a445cf8; Binance-Peg USDC UPGRADEABLE_EOA_ADMIN tx 0x677c0667ae8200599912bb66025395e3d19ca6172ae3d75154714cf56ac8f195; WBNB IMMUTABLE tx 0x48edf099d3af7890eff8b1fba314364ce223cf5bf4ec090c87f7f0f6192d5fdc; dead address no verdict tx 0x0426772e97925d731c3026954e1134c25bc655125af2fe19010cb78d6e43ac1d (consensus undetermined by design, nothing stored).

Do NOT reuse a URL already submitted as evidence in any other
submission.

## Pre-submit checklist

- [x] Studio deploy to stable Studionet (chain 61999) + live runs (USDS, Binance-Peg USDC, WETH, WBNB, beacon proxy, dead) — deployed 0xd9664C8310C91dB6BBC82391fc1d503867B3ea6A, deploy tx 0xb05b9de70a0dc6c8cc0423fc379e79e83aa5cb89c8ff0c5032b31926bc181930 FINALIZED, all 6 live cases matched
- [x] GitHub repo created by Syarif + added to the Muse GitHub App (https://github.com/syariffadilla/Proxy-Upgradeability-Oracle)
- [ ] Repo pushed (contract source must match the deployed source
      exactly)
- [ ] Title + description pasted exactly as above (no em-dash
      anywhere, including the title)
- [ ] 2 IC slots this week: 0 of 2 used at last check (25 Nov)
