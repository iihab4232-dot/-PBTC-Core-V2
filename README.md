# PBTC Core V2 — Experimental Devnet

Runnable educational prototype of an independent PBTC-like chain. **Not production mainnet software; do not use for real funds.** See `README_AR.md` for Arabic setup and `docs/MAINNET_CHECKLIST.md` for launch requirements.

## Engineering milestone 03

Adds a reference SQLite UTXO state engine with undo records and a cumulative-chainwork header index. These components are not yet integrated into the current node/P2P path; this remains a preparation build, not a mainnet release. See `docs/MAINNET_MILESTONE_03_AR.md`.

## Engineering milestone 04

Added a policy-layer mempool for confirmed-UTXO spends, signature and conflict checks, fee policy, coinbase maturity, memory limits, removal, and deterministic block selection. It is not yet wired into mining, RPC, or P2P and is not a mainnet release. See `docs/MAINNET_MILESTONE_04_AR.md`.

## Milestone 05 — Mempool/mining/UTXO integration

This milestone adds `pbtc/mining.py`, which rebuilds the derived UTXO index from the active chain, selects eligible mempool transactions, adds their fees to the coinbase reward, validates/applies UTXO changes, submits the block to the chain engine, and removes included transactions after acceptance. See `docs/MAINNET_MILESTONE_05_AR.md` for scope and limitations.

This remains an engineering testnet integration, not a mainnet release.

## Milestone 08 — Persistent side-branch index

Adds a SQLite-backed full-block index retaining side branches and cumulative work, with locator/common-ancestor/block-range APIs. See `docs/MAINNET_MILESTONE_08_AR.md`. This index is not yet part of one crash-atomic transaction with the active chain and UTXO database; this release is not mainnet-ready.


## Engineering milestone 09 — headers-first synchronization

P2P v2 now supports `get_headers` with a block locator and `get_blocks_by_hash`. The node validates header linkage, height, compact target, expected difficulty, and proof of work before fetching full blocks. Downloaded blocks must exactly match the previously validated headers before the candidate chain is passed to the reorganization engine. `node-v2` now uses `sync_headers_first`.

34 tests passed in the build environment, including headers-first synchronization and a greater-work peer-branch reorganization. This remains testnet engineering: headers still carry txid lists rather than a canonical fixed-width Merkle-root header, peer authentication/encryption are absent, MTP/future-time consensus rules are not fully frozen, and chain JSON plus SQLite UTXO are not one atomic database transaction. See `docs/MAINNET_MILESTONE_09_AR.md`.

## Milestone 10 — Merkle and binary header reference

Added an isolated reference module for Merkle roots, mutation detection, and a fixed 80-byte binary header. It is intentionally not wired into the active block hash or P2P protocol: enabling it changes consensus hashes and requires a new genesis and network identifier. See `docs/MAINNET_MILESTONE_10_AR.md`.


## Milestone 11 — BlockV2 envelope

`BlockV2` binds the fixed-width header to transaction IDs using a Merkle root. The initial envelope used an experimental transaction body encoding and remains isolated from the active chain.

## Milestone 12 — PBTC-TX2 binary transaction codec

Adds an explicit bounded binary transaction codec (`pbtc/txcodec_v2.py`), `Transaction.serialize_v2()` / `txid_v2()`, and switches the experimental `BlockV2` envelope from JSON bodies to PBTC-TX2. 54 tests pass in the build environment. This is not activated in the active chain, miner, or P2P path; legacy JSON signing and experimental string addresses remain. See `docs/MAINNET_MILESTONE_12_AR.md`.

## Latest update: Milestone 13
Experimental Base58Check P2PKH addresses/scripts and input-specific V2 SIGHASH with Low-S verification were added. See `docs/MAINNET_MILESTONE_13_AR.md`. These modules are not wired into the active consensus path and do not make this a mainnet-ready node.


## Milestone 14
See `docs/MAINNET_MILESTONE_14_AR.md` for the experimental V2 transaction/block state transition validator and its limitations.

## Milestone 15 — Atomic V2 state engine

Added experimental `pbtc.v2_state_db` for atomic SQLite persistence of V2 blocks and UTXO state, including header/parent/height/difficulty/MTP, Merkle and PoW checks. See `docs/MAINNET_MILESTONE_15_AR.md`. It is not yet activated in the CLI/P2P runtime and is not mainnet-ready.

## Mainnet engineering milestone 16 — V2 read-only operations RPC

Added `pbtc/v2_rpc.py`, a read-only JSON-RPC inspection API for the experimental V2 SQLite state database. It exposes chain height/tip/chainwork, stored blocks, UTXO lookups, UTXO count, and a structural database audit. It binds only to loopback addresses and has no transaction submission, mining, or state-mutating methods.

```bash
python -m pbtc.cli v2-info --datadir ./pbtc-v2-data
python -m pbtc.cli v2-audit --datadir ./pbtc-v2-data
python -m pbtc.cli v2-rpc --datadir ./pbtc-v2-data --host 127.0.0.1 --port 18446
```

This is an operator inspection API, not a production public RPC endpoint. The V2 database remains single-active-chain only; V2 side-chain storage/reorganization, consensus activation, final genesis/network parameters, and independent security review remain outstanding. See `docs/MAINNET_MILESTONE_16_AR.md`.

## Milestone 17 — Experimental V2 mining

Added `pbtc/v2_mining.py` and the `v2-mine-testnet` CLI command. It mines subsidy-only `BlockV2` blocks and atomically connects them to `V2StateDB`.

```bash
python -m pbtc.cli v2-mine-testnet --datadir ./pbtc-v2-data --address '<PBTC_V2_TEST_ADDRESS>' --expected-bits 0x207fffff --median-time-past 0
```

This is not Mainnet mining: expected difficulty and MTP are operator-supplied; V2 mempool selection and fee collection are not implemented; address version `0x35` remains experimental; final genesis and V2 reorg are not implemented. See `docs/MAINNET_MILESTONE_17_AR.md`.

## Milestone 18 — V2 mempool and fee-aware test mining

Adds an in-memory TX2 mempool with signature/confirmed-UTXO checks and outpoint reservations, plus optional `--tx-file` integration in `v2-mine-testnet`. Selected transaction fees are added to the coinbase reward; included entries are removed only after the block commits. Unconfirmed-parent chains, persistent/network-relayed mempool, RPC/P2P submission, finalized difficulty/MTP, V2 reorg, and mainnet genesis remain unsupported. See `docs/MAINNET_MILESTONE_18_AR.md`. Testnet engineering only.
