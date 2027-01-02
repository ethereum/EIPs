# EIP-8437 conformance assets

Run from the repository root with Python 3.9+, `pycryptodome` and `rlp`:

```sh
python3 assets/eip-8437/check_vectors.py
```

`--write` regenerates the synthetic announcement and wrapper JSON files and refreshes the proof vectors' transaction ordering and announcement metadata without changing their proof bytes. The checker tests hints, request matching, compact retries, manifest bounds and relay-policy examples using a pinned transaction fixture. It does **not** establish conformance to the SSZ transaction format, execute transactions, verify STARKs or KZG proofs, or run a client network. The synthetic transaction bodies are not execution-valid fixtures.

Response packing uses the 2 MiB soft target; a response exceeding that target is not inherently malformed. A regression case accepts a response above 4 MiB whose individual wrappers remain bounded. Client integration must separately enforce the inherited `eth` and RLPx message-size limits, including before decompression.

## SSZ core requirements

The draft targets [EIP-8141's SSZ transaction format at d3e98c67](https://github.com/etan-status/EIPs/blob/d3e98c674e6cab524dc45934595803bae3a425db/EIPS/eip-8141.md#transaction-hash). The transaction hash is Keccak-256 of the type byte followed by the SSZ transaction root. Each omitted proof must retain its SSZ subtree root, with its declared length in the payload; aggregate verification must authenticate that root. This does not change the Keccak-based wrapper, coverage or encoding hashes.

[EIP-8141's reference vectors and tests](https://github.com/etan-status/EIPs/tree/d3e98c674e6cab524dc45934595803bae3a425db/assets/eip-8141) cover SSZ transaction hashing, including reconstruction with proof roots. They do not define the aggregate-form wire encoding. End-to-end SSZ wrapper vectors require that core encoding and an aggregate that binds omitted-proof roots; the fixtures below do not establish either.

## Legacy transaction fixture

The fixture follows [ethereum/EIPs#12714 at 040e94a4](https://github.com/lightclient/EIPs/blob/040e94a488a536414436b5a574ccca9355f088ce/EIPS/eip-8141.md) and [ethereum/EIPs#12787 at aa1000b8](https://github.com/Marchhill/EIPs/blob/aa1000b8ae8da85e5824e8b923b1ea8780bfba71/EIPS/eip-8288.md): only `LEANSPHINCS_VERIFIER` frames with zero flags, a 64-byte claim, a 7740-byte proof and at least 13300 execution gas are aggregatable; each maps to `(0x10, resolved_msg, key)`. The gas floor is warm protocol-verifier entry (100) plus native verification (13200), not the intrinsic per-frame cost. Stripped data remains `[key || msg, proof_length]`. Blob transactions use EIP-7594's version-1 sidecar with the blob list elided; non-blob transactions use the plain typed payload. Size tests reconstruct the complete pooled length from stripped proof lengths, including enclosing RLP prefixes.

The protocol-verifier address `0x81a3` is a fixture assignment retained from [Nethermind's Layer 2 at 1a03e116](https://github.com/NethermindEth/nethermind/blob/1a03e1165716b93a082d3f761713783deb6bcbc1/src/Nethermind/Nethermind.Core/AggregatedDependency.cs), not a protocol address. The aggregate-capacity boundary tests use a sample value of 256. These fixtures do not activate either core proposal.

For complete forms, `transaction_id()` implements the pinned revision's hash over the signature hash and `witness_hash`, not the SSZ transaction hash. Its committed-proof and flag tests belong to that revision. Cheap retained-proof failure is tested before the aggregate-verifier callback; callbacks are stand-ins, not native cryptographic checks.

The pinned core fixture lacks the omitted-proof roots required by this draft. Wire tests supply hashes externally through `fixture_aggregate()` from complete fixtures; `transaction_hashes` in the wrapper vectors and `complete_transactions` in the proof vectors are test inputs, not added wire fields. The adapter rejects conflicting hashes for identical stripped bytes. These fixtures do not establish SSZ hash reconstruction or aggregate binding of proof lengths and roots.

The wire dependency hint is Keccak-256 of concatenated core-defined dependency byte strings, without their enclosing RLP prefixes. The pinned fixture uses 96-byte triples; its `block_deps_hash` hashes only each message and key, so the two digests differ. The transport checker does not impose that layout. A separate synthetic codec tests variable-length, self-delimiting entries and keeps equal claims with different proof lengths or commitment bytes distinct. This codec is test-only; it does not specify a core encoding, compute SSZ proof roots or establish cryptographic binding.

Announcement tests cover plain, blob-only and mixed wrappers, reserved flag bits and the 6,787-byte maximum. A false blob flag is rejected before either retained-proof or aggregate verification; the flag provides no cell-provider evidence.

## Proof checks

`proof-vectors.json` contains one genuine leanVM aggregate proof and a proof-byte mutation, with expected outcomes `proof-valid` and `validation-failure`. The file pins the leanVM aggregation protocol version and the bindings release that produced it. A client must use a verifier of that protocol version to check these outcomes; the Python checker verifies only the preserved statement, proof checksum, regenerated wrapper encoding and announcement matching. Both proof variants intentionally pass transport checks.

The proof covers one leanSPHINCS claim from a fixed seed. Its proof-frame transaction envelopes use explicit messages matching the proven dependency; the complete-form inputs carry the corresponding signature from that seed. `recursive-stark` contains the bare proof bytes from the bindings' `to_bytes`, without a transport version byte. This does not establish account authorization, execution validity or compatibility with another aggregation protocol version. The second large same-coverage proof is unnecessary for the wire test: synthetic different-proof bytes exercise that case.

To regenerate the proof, with `py-lean-pq` 0.19.2 installed, run:

```sh
python3 assets/eip-8437/check_vectors.py --generate-proof-vectors
```

The generator verifies the new proof and checks that the mutation is rejected. With the same bindings release, a rerun reproduces the file. The plain checker does not run cryptographic verification.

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

- Aggregate first: after full validation, match ordinary announcements by transaction hash and avoid redundant proof fetches unless needed for relay or local use. An unverified hint or manifest must not suppress ordinary fetching or delay propagation. A blob transaction received only through a wrapper must complete sampling through cell offers and requests using that same identifier.
- Complete form first: still fetch a useful aggregate; resolve compact references from core-normalized encodings, retrying in full when retained proofs or blob metadata differ.
- Peer without aggregate support connects: retain and serve already-held proofs within budgets, without requiring recovery of every aggregate-covered transaction. Selective recovery must never serve an incomplete form through ordinary transaction gossip.
- Reorg recovery: reuse an orphaned block aggregate only under current verification rules, checking transaction validity and retained witnesses under the new head. Relaying a subset requires an exact-union proof and a bounded wrapper; local coverage does not waive those requirements.
- Form upgrades: accept the complete form after the aggregate form, and vice versa, without a replacement fee bump. Invalid incoming proof material must not overwrite a valid held copy. Verify that newly available raw proofs can serve peers without aggregate support.
- Relay accounting: already-pending identifiers remain eligible; quota refusals and entries awaiting cells are neutral. Reconsider held wrappers after sampling completes. Neither a callback model nor the wire vectors establish these client behaviors.
- Failure accounting: repeated invalid retained proofs under matching rules and verifier code may trigger peer penalties across distinct wrapper hashes. Context changes and local data or budget refusals must not count as invalid proofs. This requires client integration tests; the checker has no peer-scoring implementation.
