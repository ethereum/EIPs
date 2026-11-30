# EIP-8437 conformance assets

Run from the repository root with Python 3.9+, `pycryptodome` and `rlp`:

```sh
python3 assets/eip-8437/check_vectors.py
```

`--write` regenerates the synthetic announcement and wrapper JSON files. The checker tests encoding, the pinned fixture's claim mapping and witness positions, hints, request matching, compact retries, manifest bounds and relay-policy examples. It does **not** execute transactions, verify STARKs or KZG proofs, or run a client network. The synthetic transaction bodies are not execution-valid fixtures.

Response packing uses the 2 MiB soft target; a response exceeding that target is not inherently malformed. A regression case accepts a response above 4 MiB whose individual wrappers remain bounded. Client integration must separately enforce the inherited `eth` and RLPx message-size limits, including before decompression.

## Core inputs

The pooled form and claim resolution follow [kevaundray/EIPs#7 at ed7da311](https://github.com/kevaundray/EIPs/blob/ed7da311a1177a757f0d8a0c5a85a77231c967b7/EIPS/eip-8141.md). The leanSPHINCS verifier address and message/key mapping are pinned to [Nethermind's Layer 2 at 1a03e116](https://github.com/NethermindEth/nethermind/blob/1a03e1165716b93a082d3f761713783deb6bcbc1/src/Nethermind/Nethermind.Core/AggregatedDependency.cs). This is one core fixture, not a transport restriction on encodings or aggregatable verifiers. In this fixture, `transaction_hash()` is the stable `tx-id`, and `normalize()` converts a complete form to aggregate form. These fixtures do not assign a protocol address or activate the core proposal.

The fixtures do **not** validate [ethereum/EIPs#12714](https://github.com/ethereum/EIPs/pull/12714). Its PROOF-frame proposal at `9c7074e0` leaves aggregate encoding to a later EIP and hashes proof bytes into transaction identity. Activation needs core-defined aggregate encodings, stable identifiers and lookup-hash correspondence before replacement fixtures can be produced. A signature hash alone is insufficient when uncommitted proof bytes remain readable by execution. The core integration suite must test retained readable proofs, committed proofs, proof lengths and limits, and matching complete and aggregate forms without changing ordinary retrieval hashes.

The wire dependency hint is always Keccak-256 of the encoded triples. The circuit digest follows the pinned verifier's definition. The two definitions may produce equal bytes in a prototype; implementations must not assume that equivalence across verifier changes.

## Proof checks

`proof-vectors.json` contains one genuine aggregate proof and a proof-byte mutation, with expected outcomes `proof-valid` and `validation-failure`. The file pins the verification key, backend revision, library hash and generator. A client must use that verifier to check these outcomes; the Python checker verifies only the preserved statement, proof checksum, regenerated wrapper encoding and announcement matching. Both proof variants intentionally pass transport checks.

The proof and its dependency set are preserved from [the proof fixtures at 5c8a72cb](https://github.com/Marchhill/EIPs/blob/5c8a72cbe47167bcd0f620a4b9deb8d9eb47bae4/assets/eip-8518/proof-vectors.json). Its new transaction envelopes use explicit messages matching the proven dependency. This does not establish account authorization, execution validity or compatibility with a different aggregation key. The second large same-coverage proof is unnecessary for the wire test: synthetic different-proof bytes exercise that case.

To reproduce the envelope conversion, save that pinned source file locally and run:

```sh
python3 assets/eip-8437/check_vectors.py --import-proof-vectors /path/to/source-proof-vectors.json
```

Producing a new proof requires the generator and backend identified in the file. Re-encoding a wrapper does not regenerate its proof. Cryptographic verification requires the pinned Linux backend and was not run by the Python checker.

## Client suites and remaining coverage

| Layer | Suite | Scope |
| --- | --- | --- |
| Wire and policy examples | `check_vectors.py` | Deterministic local checks; no cryptographic verifier or network |
| Aggregate cryptography | `proof-vectors.json` with its pinned verifier | Genuine proof acceptance and specified mutation rejection |
| Core and client integration | [Nethermind Layer 2](https://github.com/NethermindEth/nethermind/pull/16463), [Layer 3](https://github.com/NethermindEth/nethermind/pull/16469) | Claim resolution, builder proofs, pool, relay, cells and reorg tests |
| Peer conformance | [eth/74 suite](https://github.com/Marchhill/go-ethereum/pull/1), [eth/76 suite](https://github.com/Marchhill/go-ethereum/pull/2) | `devp2p rlpx eth76-test`; the eth/76 suite at `9dca298b` uses stand-in proofs for negative transport cases |

The external suites still use the experimental `eth/76` capability name; they must select `eth/75` to test this draft. They are separate implementations, not dependencies of this checker. Their heads may change; the reviewed Layer 3 revision is `020f2a6b`. They must be updated to exercise the acceptance and recovery rules in this draft, including all-pending useful aggregates, current-head custom-verifier context, type-6 cell providers, compact retry IDs, and reorg recovery without raw witnesses.

Layer 3 reports a four-node propagation run with scaled resource limits. That is useful evidence, but does not establish aggregate-only multi-hop propagation: ordinary pooled gossip was also available. An acceptance test should give the source a valid aggregate, withhold its omitted raw witnesses from the other nodes, and check admission and onward announcement across at least three hops. Repeat with all transactions already pending to exercise the relay threshold, and with an invalid aggregate to verify rejection. Mixed-version witness retention, blob sampling and an independent client remain separate integration checks.

Client integration must also exercise arrival order and selective recovery:

- Aggregate first: after full validation and checked correspondence to the ordinary lookup hash, avoid redundant proof fetches unless needed for relay or local use. An unverified hint or manifest must not suppress ordinary fetching or delay propagation.
- Complete form first: still fetch a useful aggregate; resolve compact references from core-normalized encodings, retrying in full when retained proofs or blob metadata differ.
- Peer without aggregate support connects: retain and serve already-held proofs within budgets, without requiring recovery of every aggregate-covered transaction. Selective recovery must never serve an incomplete form through ordinary transaction gossip.
- Reorg recovery: reuse an orphaned block aggregate only under current verification rules, checking transaction validity and retained witnesses under the new head. Relaying a subset requires an exact-union proof and a bounded wrapper; local coverage does not waive those requirements.
