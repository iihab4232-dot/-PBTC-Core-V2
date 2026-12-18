# Mainnet readiness checklist

- [ ] Freeze and publish a byte-level serialization specification and test vectors.
- [ ] Define chain selection by cumulative work, header sync, reorg handling, checkpoints policy, and finality assumptions.
- [ ] Implement atomic UTXO database transactions, crash recovery, pruning, and database migrations.
- [ ] Complete mempool validation, fee policy, replacement/eviction, orphan handling, and relay limits.
- [ ] Complete peer discovery, handshake versioning, peer scoring, bans, DoS limits, and encrypted/authenticated transport where appropriate.
- [ ] Harden RPC with least privilege, TLS/reverse proxy guidance, rate limits, audit logs, and safe defaults.
- [ ] Specify address checksum/versioning, wallet backup/import, key rotation, and hardware-wallet interfaces.
- [ ] Add difficulty-retarget edge-case tests, timestamp median rules, future-time limits, overflow checks, and monetary invariants.
- [ ] Add multi-node integration tests, deterministic consensus vectors, fuzzing, property tests, and adversarial network simulations.
- [ ] Obtain independent cryptographic and protocol audits; fix all critical/high findings.
- [ ] Run a public testnet for an extended period and publish reproducible builds and release signatures.

Until every critical item is addressed, this repository must remain labelled experimental Devnet.
