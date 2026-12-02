---
eip: 8437
title: eth/75 - Mempool Aggregation Transport
description: Adds proof wrappers, coverage discovery and compact retrieval for mempool aggregation
author: Marc Harvey-Hill (@Marchhill), Daniil Ankushin (@AnkushinDaniil), Manuel Arto (@manusw7), Csaba Kiraly (@cskiraly)
discussions-to: https://ethereum-magicians.org/t/eip-8437-eth-75-mempool-aggregation-transport/29934
status: Draft
type: Standards Track
category: Networking
created: 2026-10-05
requires: 2481, 8070, 8141, 8288, 8512
---

## Abstract

This EIP defines `eth/75`, extending [EIP-8512](./eip-8512.md) with aggregate proof wrappers, coverage hints, transaction manifests and compact retrieval.

## Motivation

Transactions with individual proofs propagate through ordinary transaction gossip, and builders can aggregate them without this protocol; wrapper exchange is needed only for mempool aggregation.

Relaying reusable aggregates can replace many individual proofs with one proof and reduce the proving work left to builders during block construction. Aggregators can produce overlapping proofs for the same transactions. Wrapper hashes alone do not identify equivalent coverage when proof bytes differ, and repeatedly transmitting transaction encodings wastes bandwidth. Aggregate propagation needs coverage-aware discovery and retrieval.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

Activation requires [EIP-8141](./eip-8141.md) and [EIP-8288](./eip-8288.md) core rules defining:

- A canonical *complete form* carrying a transaction's individual proofs, and an *aggregate form* omitting only proofs replaceable by aggregate coverage, with deterministic conversion between them when the proofs are held.
- Which claims can be aggregated and their mapping to EIP-8288 dependencies, including the conditions under which their proofs may be omitted.
- The length of the complete pooled encoding with blob data elided, derivable from either form.

These definitions are core requirements, not new transaction encodings or hashing rules introduced by this protocol.

`eth/75` extends `eth/74` and uses its message semantics except as specified below. Status (`0x00`) is unchanged; the protocol version and new message IDs are provisional. Request IDs follow [EIP-2481](./eip-2481.md). The *mempool fork* is selected by configured activation timestamps at the client's current Unix time in seconds, independently of its head block.

In the Recursive Length Prefix (RLP) encodings below, `P` is a nonnegative integer (zero encodes as the empty byte string), `B` is a byte string, and `B_n` is a byte string of exactly `n` bytes.

### Wrapper encoding

The canonical wrapper carries an [EIP-8288](./eip-8288.md) aggregate as `[transactions, deps, recursive-stark]`:

- `transactions`: a nonempty list of aggregate-form transaction encodings, as byte strings in strictly ascending transaction-hash order, without duplicates.
- `deps`: the sorted, deduplicated union of the transactions' aggregatable claims, mapped to EIP-8288's strictly byte-lexicographically ordered 96-byte dependencies.
- `recursive-stark`: one nonempty, bare EIP-8288 leanVM aggregate proving exactly the claims of `deps` under the mempool fork's aggregation protocol version, without an added version byte or block-proof envelope.

Each enclosed transaction MUST have at least one aggregatable claim under the mempool fork's core rules.

Transactions use the core-defined aggregate form and EIP-8141's network encoding. Only the aggregate proof substitutes for omitted proofs; all other proofs remain present. Core-required proof lengths, commitments and verification limits MUST be preserved and enforced. Proof bytes readable by transaction execution MUST NOT be omitted merely because their claim is covered. Blob data is elided per [EIP-8070](./eip-8070.md), leaving its field as an RLP empty list (`0xc0`), with commitments and cell proofs retained; transactions without blobs have no blob sidecar.

The complete canonical RLP encoding MUST be at most `MAX_WRAPPER_BYTES = 2**21` (2 MiB). EIP-8288's `MAX_AGGREGATED_DEPS` bounds `len(deps)`, and `MAX_DEPENDENCY_PROOF_BYTES` bounds the bare proof. Its per-transaction `MAX_SIGS_PER_TX` applies to pool admission, not to the wrapper's union. Wrapper identity is Keccak-256 of this complete encoding. Hash references are transport-only and MUST be resolved before applying the byte bound or computing the hash. An aggregate form with omitted proofs MUST NOT be served as a complete transaction.

### New messages

Messages use canonical RLP with the structures below and no extra fields or trailing bytes. Until the mempool fork enables the corresponding core verifier and aggregation rules, clients MUST NOT send wrapper messages and MUST ignore received ones without penalties; underlying transport size limits still apply.

#### NewProofWrapperHashes (0x18)

`[[length₀: P, hash₀: B_32, deps-hash₀: B_32, tx-list-hash₀: B_32, flags₀: P], ...]`

Announce 1–64 held, validated wrappers in strictly ascending hash order, with canonical length 1–`MAX_WRAPPER_BYTES`. Peers SHOULD announce newly validated wrappers to every connected `eth/75` peer, subject to the relay and suppression rules below, and on connection up to 64 offered wrappers covering pending transactions, most recent first.

The complete announcement payload MUST NOT exceed 6,787 bytes. Receivers MUST check this bound before decoding.

- `deps-hash`: Keccak-256 of the concatenated 96-byte entries in `deps`.
- `tx-list-hash`: Keccak-256 of the concatenated, ascending transaction hashes.
- `flags`: bit `0x01` is set if and only if at least one transaction carries blobs; all other bits MUST be zero. This is a fetch-scheduling hint, not cell-provider evidence.

The wire hint `deps-hash` and EIP-8288's `get_deps_hash(deps)` header commitment are independently defined; clients MUST compute each using its own definition.

Under the same verification rules, peers SHOULD suppress hashes already exchanged on the connection; they MAY re-announce after a local interval or eviction from the connection's bounded record. Requesters MAY skip a fetch when both digests match a held, validated wrapper. Hints alone establish no coverage or validity; matching only `deps-hash` does not identify the transactions.

Peers SHOULD announce a wrapper only if it adds aggregate coverage or reduces proof bytes or locally estimated verification work for the recipient. Compare against held, validated aggregates whose hashes either peer has announced on the connection or whose bodies have been exchanged, under the same verification rules. Knowing a transaction or its raw witness does not establish aggregate coverage. Verification-work estimates use local verification-only measurements, not gas charges.

Relay policy should count pending or newly admitted transactions as eligible, transaction-level refusals as rejected, and quota or cell-sampling deferrals as neither. Clients SHOULD announce an unchanged wrapper only if at least one transaction is eligible and eligible transactions are no fewer than rejected ones, subject to coverage suppression.

#### GetProofWrappers (0x19)

`[request-id: P, compact: P, [hash₀: B_32, hash₁: B_32, ...]]`

Request 1–32 distinct wrapper hashes previously announced by the responder on this connection under the same verification rules. Responders MUST treat other hashes as unavailable without penalizing the request, since announcement records may be bounded. `compact` is `0` or `1`: with `0`, returned wrappers MUST contain aggregate-form transaction encodings without references; with `1`, responders MAY use [hash-based omission](#hash-based-omission).

#### ProofWrappers (0x1a)

`[request-id: P, [[hash₀: B_32, wrapper₀], [hash₁: B_32, wrapper₁], ...]]`

Return available validated wrappers as embedded RLP items in the [wrapper encoding](#wrapper-encoding), paired with their canonical hashes, in request order with omissions allowed and no repeats. The recommended soft response limit is 2 MiB. Responders SHOULD stop after reaching it, returning complete wrappers only. Existing `eth` and RLPx message-size limits apply. Empty responses are permitted.

Requesters MUST match distinct requested hashes in order and check canonical hashes and full lengths against the responder's announcements. They re-request hashes after the last returned wrapper; earlier omissions are unavailable from that peer. Requesters SHOULD fetch each wrapper from one announcer at a time and try another after an empty response or timeout.

Responders whose serving budget is spent SHOULD return an empty response rather than omit wrappers or stay silent. Requesters SHOULD NOT penalize an empty response or count it toward a limit on sources tried for a wrapper. They MAY score earlier omissions in a nonempty response in proportion to the requested wrappers withheld, and SHOULD count an unanswered request against the peer.

#### GetProofWrapperManifests (0x1b)

`[request-id: P, [hash₀: B_32, hash₁: B_32, ...]]`

Request the manifests of 1 to 32 distinct wrappers, each previously announced by the responder on that connection under the same verification rules; responders treat other hashes as GetProofWrappers does. A wrapper's manifest is the strictly ascending list of all its transaction identifiers, regardless of transaction count. Requesters SHOULD fetch a manifest only when comparing its identifiers with held coverage may avoid a wrapper fetch; otherwise they SHOULD request the wrapper directly.

#### ProofWrapperManifests (0x1c)

`[request-id: P, [[hash₀: B_32, [tx-hash₀: B_32, ...]], ...]]`

Return the manifests of available validated wrappers, paired with their hashes. ProofWrappers' response matching, omission and retry rules, soft response limit, transport size limits, empty responses and scoring apply, with complete manifests in place of wrappers, and served manifests count toward the serving budget. Requesters MUST check a manifest on arrival as specified under [Validation](#validation), and against the wrapper if they fetch it.

### Hash-based omission

Compact responses reconstruct the same canonical wrapper using locally cached transaction encodings.

- With `compact = 1`, responders MAY replace transaction bytes with `[encoding-hash: B_32]`, if smaller. They SHOULD do so when prior transaction or wrapper exchanges, or announcements, indicate the requester can reconstruct the encoding. The hash is Keccak-256 of the aggregate transaction bytes, excluding the enclosing Recursive Length Prefix (RLP) string prefix. References are RLP lists; transactions are byte strings.
- A validated complete transaction can supply a cache entry by applying the core-defined conversion to aggregate form and eliding blob data. Retained proofs and sidecar metadata MUST be preserved. Requesters MUST resolve references by encoding hash from any locally cached, validated aggregate transaction encoding, regardless of which peer supplied it, and check their hashes. The complete wrapper determines identity and byte limits; reconstruction MUST stay within the announced length.
- On a missing encoding, requesters MUST discard the compact item and SHOULD retry with `compact = 0` and a fresh request ID. Cache misses MUST NOT incur penalties.

### Transaction and blob propagation

Complete forms follow EIP-8141's ordinary transaction propagation, including its restrictions on Transactions (`0x02`) and its pooled retrieval rules. Aggregate coverage does not make an incomplete form serveable there. Type-6 announcements and requests use the transaction hash; other transaction types retain their existing lookup hashes.

Validated forms with the same transaction hash MUST share one pool entry. Clients SHOULD attach new proofs or coverage within local budgets; a shared identifier alone MUST NOT authorize overwriting held proof material. Wrappers retain their original bytes. Different identifiers follow ordinary replacement rules.

Clients SHOULD avoid fetching complete proofs for a transaction already supplied and fully validated through an aggregate, unless needed for ordinary relay or local use. Unverified hints or manifests MUST NOT suppress ordinary transaction fetching. Holding complete transactions SHOULD NOT by itself suppress an otherwise useful aggregate fetch. Clients SHOULD NOT delay ordinary propagation while awaiting aggregation.

For blob-carrying type-6 transactions on eth/75:

- Apply EIP-8070's sparse-blobpool rules. A responder lacking complete proofs treats GetPooledTransactions as unavailable; it MAY still announce and serve cells for a validated aggregate-form transaction.
- NewPooledTransactionHashes' `cell_mask` applies to every type-3 and blob-carrying type-6 transaction in the message. Each set bit promises that column for every blob of each such transaction. `size` is the complete pooled encoding's length with blob data elided, never the aggregate-form length.
- GetCells (`0x14`) and Cells (`0x15`) use EIP-8070's shared-mask forms, `[request-id, hashes, cell-mask]` and `[request-id, hashes, cells, cell-mask]`, with the transaction hash for type-6 entries.
- Receivers MUST validate the transaction's aggregate and retained proofs, or its complete proofs, and match its transaction hash before treating cell announcements as provider evidence or retrieving cells. Masks for unknown type-6 identifiers MAY be retained in bounded storage until the payload is known. Non-blob type-6 transactions ignore the mask.
- Wrapper announcements establish no cell provider. EIP-8070's availability checks MUST complete before pool admission; valid wrappers may be held pending sampling. Cell offers do not promise complete transaction forms.

### Peers without aggregate transport

Clients MUST send wrapper messages only on `eth/75` connections. While connected to peers using only ordinary transaction propagation, clients SHOULD retain already-held complete proofs for pending transactions and propagate their complete forms, even when aggregates cover them. Clients MAY recover missing proofs selectively for ordinary relay; connecting such a peer does not require recovering the entire pool. Retention and recovery remain subject to local budgets and current verification rules. Clients MAY release data retained solely for such peers when none remain connected.

An aggregate cannot reconstruct omitted proofs. A transaction for which no complete proofs remain is available only through aggregate transport. A wrapper discarded as unsupported on one connection is not thereby invalid; that discard MUST NOT suppress fetching the same hash from a compatible peer.

### Validation

Clients MUST check transport and hints before proof verification, verify the aggregate against the exact mapped dependency union, and validate all retained proofs under EIP-8141 before announcement, serving, reaggregation or transaction admission. Decoders MUST accept structurally valid dependencies with unknown scheme identifiers; active core rules determine validity.

- Retained custom-verifier proofs MUST be checked under EIP-8141's active pure-context rules, with the verifier code at the canonical head. Pool simulation remains separate from proof validation.
- Clients SHOULD check cheap retained proofs before the aggregate and cache aggregate verdicts independently of wrapper identity. Cached verdicts MUST match the proof inputs, statement, verification rules, verifier code and execution limits. Changed retained proofs still require validation.
- Before retained-proof execution, clients MUST enforce EIP-8141's `MAX_VERIFY_GAS` public-mempool bound per transaction and bound total retained-proof work per wrapper. Refusal under these limits is a policy decision, not proof invalidity.
- Received data MUST remain in bounded request-scoped storage until validation completes and be discarded on cancellation or timeout. Before decoding or hashing bodies or manifests, requesters SHOULD check that the request is outstanding and its connection open.
- When the mempool fork's verification rules change, wrappers validated only under the previous rules MUST NOT be served, announced or used to suppress announcements.
- Transport item-count, hard byte-length and response-order violations SHOULD cause disconnection. Malformed encodings, unmatched responses, hash or length mismatches, and references in a `compact = 0` response MUST be discarded and MAY cause penalties or disconnection. Crossing the soft response limit alone MUST NOT cause penalties.
- A manifest MUST be a nonempty, strictly ascending list of 32-byte transaction hashes with `len(rlp([tx-hash₀, ...])) < announced_length`; this excludes the wrapper-hash pair and response envelope. Its concatenated hashes MUST hash to the sender's `tx-list-hash` on arrival.
- Before proof verification, clients MUST check the serving peer's announcement digests, blob flag and any manifest against the reconstructed wrapper. A mismatch MUST cause discard and SHOULD cause disconnection of that peer, independently of proof validity. Hints and manifests are kept per peer; unverified claims MUST NOT suppress another peer's offer or establish validated coverage.
- Pool rejection of a transaction does not invalidate its covering wrapper and MUST NOT incur peer penalties. Clients MAY retain and serve a fully validated wrapper within local budgets even if no transaction is admitted. The [announcement rules](#newproofwrapperhashes-0x18) still apply.
- Aggregate, retained-proof or dependency-rule failures MUST cause discard. Clients MAY deprioritize or rate-limit further fetches. Penalties or disconnection for these failures are permitted only for repeated retained-proof failures attributable to invalid proof data under the same verification rules and verifier code. Fork disagreement, unavailable local data and local budget refusals MUST NOT count. Failure histories MUST be scoped to those rules and code; thresholds and decay are local policy.
- Clients MAY deprioritize, rate-limit or disconnect peers that repeatedly fail to answer requests. Responders SHOULD skip requests from closed connections and bound served bytes globally and fairly between peers.

### Resource bounds and recovery

Clients MUST bound outstanding requests, buffered and cached bytes, compact reconstruction and verification work per peer and globally. Global limits MUST apply across node identities. Budget exhaustion permits deferral or refusal, not an invalidity verdict. Accounting, scheduling and retention policies are local choices.

A transaction returned by a reorg with omitted proofs MUST NOT re-enter the pool until held, verified aggregate coverage or complete individual proofs satisfy all its claims under the new head. Missing coverage is unavailability, not proof invalidity.

Coverage MAY come from an orphaned block's aggregate that verifies under the current rules. Transaction and retained-proof checks under the new head still apply, as do the exact dependency-union and size rules for relayed wrappers.

## Rationale

Individual signatures have no shared proof to amortize. EIP-8141's ordinary propagation already carries the transaction with the proofs needed to validate it. Wrappers serve the separate purpose of reusing one proof across transactions; they need neither a mode field nor direct-witness metadata. They carry transaction data and any uncovered proofs so receivers can validate without awaiting another object.

The signature hash is not a substitute for the transaction hash: it may omit proof bytes that transaction execution can read. The wire-level Keccak hashes do not constrain the core's transaction-hash construction.

Dependency and transaction digests identify equivalent coverage despite different proof bytes. `tx-list-hash` distinguishes transactions sharing dependencies. The wire dependency digest uses a fixed hash of encoded triples rather than EIP-8288's header commitment, allowing checks independent of fork rules.

The blob flag lets receivers budget cell-availability work before fetching; announced wrapper length does not account for that work.

Varying invalid retained proofs can create many wrapper hashes around one valid aggregate, bypassing duplicate suppression without another proving step. Repeated-failure penalties address this reuse; they are scoped to verifier code and verification rules because honest peers at different heads or forks can disagree.

Identifier-only manifests identify exact overlap; filter-based hints would save a round trip but introduce false positives. Fee-based ranking uses transactions already held. Requesting the wrapper directly avoids a round trip when overlap would not affect the decision. Compact responses reuse encodings from any peer, including normalized complete transactions. Encoding hashes bind retained proofs and blob metadata as well as transaction bodies; a stable transaction identifier need not. A full retry handles cache misses without another request protocol.

When individual proofs arrive first, downloading an aggregate adds proof bytes but can reduce subsequent proving work. Bandwidth savings depend on arrival order and fetch policy.

A builder can reuse a proof matching its block's exact aggregatable dependency set; otherwise merging or discarding requires another proving step. Mempool coverage alone is not a finished block proof.

## Backwards Compatibility

Complete transactions remain available through EIP-8141's ordinary propagation, including to peers without `eth/75`. Aggregate transport requires the corresponding core encoding, identity, verifier and aggregation rules; negotiating the version does not activate them. This EIP does not redefine consensus transaction hashes, signing or block-proof exchange.

## Test Cases

[Announcement vectors](../assets/eip-8437/announcement-vectors.json), [wrapper vectors](../assets/eip-8437/wrapper-vectors.json), [proof vectors](../assets/eip-8437/proof-vectors.json) and [the checker](../assets/eip-8437/check_vectors.py) cover encoding and matching using a pinned core fixture. [Conformance instructions](../assets/eip-8437/README.md) distinguish wire checks, pinned proof checks and client integration suites; an activating core encoding requires corresponding vectors.

| Case | Outcome | Expected behavior |
| --- | --- | --- |
| Valid core mapping and canonical dependency order, including repeated claims | Accept | Derive the exact dependency union using core rules |
| Complete form converted to aggregate form | Accept | Preserve the transaction hash, retained proofs, lengths and commitments required by the core rules |
| Proof bytes readable by execution, or commitment not established by coverage | Validation failure | Do not omit those bytes solely because the claim is covered |
| Signature hash matches but execution-observable proof bytes differ | Identity check | Do not infer an equal transaction hash from the signature hash |
| Complete or aggregate form of the same transaction | Identity check | Use the same consensus transaction hash for RPC, receipts, transaction and cell lookup |
| Complete pooled size derived from an aggregate form | Encoding | Restore proof byte lengths and enclosing RLP lengths; match the complete form's size |
| Aggregate-form transaction arrives before its complete form, or vice versa | Pool policy | Merge validated proof material for one transaction hash; do not require a replacement fee bump |
| Incoming retained-proof variant fails validation | Validation failure | Keep the held transaction and its proofs unchanged |
| Aggregate has more than `MAX_SIGS_PER_TX` dependencies across several individually admissible transactions | Accept | Apply the aggregate capacity and byte bounds, not a per-transaction cap to the union |
| Aggregate exceeds `MAX_AGGREGATED_DEPS` or `MAX_DEPENDENCY_PROOF_BYTES` | Reject | Check the configured bounds before cryptographic work |
| Bare proof passed to the verifier | Encoding | Pass bytes unchanged; do not strip or add a version byte |
| Count, hard size or ordering violation; duplicate request hashes or reserved flag bits | Transport fault | Reject before proof work; reject reserved flags before fetching |
| One aggregate reused with changed retained proofs | Validation and peer policy | Validate each new retained proof; repeated invalid inputs may be scored across wrapper hashes under matching rules and verifier code |
| Verification rules or verifier code change, or local data or work budget is unavailable | Peer policy | Do not carry over failures from another verification context or score a local refusal as invalid proof data |
| Cheap retained precompile proof fails, or retained-proof work exceeds policy budgets | Validation or policy refusal | Stop before aggregate verification; policy refusal is not proof invalidity |
| Proof differs from the pinned valid vector by the specified mutation | Validation failure | Proof verifier rejects; hints remain correctly matched |
| False digest, blob flag or manifest, even with an invalid proof | Transport fault | Reject before proof verification; attribute to sender |
| Missing compact reference | Retry | Discard item; request full encoding with a fresh request ID |
| Complete transaction received before a compact aggregate | Accept or retry | Reconstruct from its normalized encoding; differing retained proofs or blob metadata require a full retry |
| Reference in a full response, wrong cache entry or excessive reconstruction | Transport fault | Reject |
| Empty or partial response; unknown requested hash | Unavailable | Permit omissions and retry another source |
| Eligible/rejected counts 1/1, 1/2 and 0/1 | Relay policy | Announce, suppress, suppress respectively |
| One eligible transaction and several deferred by local quotas or cell sampling | Relay policy | Deferred entries do not count as rejected; announce if coverage is useful |
| Only transactions awaiting cells, including repeated deliveries | Relay policy | Hold within budgets and reconsider after sampling; do not yet announce |
| All transactions pending; first useful aggregate | Relay policy | Announce despite no new pool admissions |
| Validated aggregate received before an ordinary transaction announcement | Fetch policy | Avoid redundant proof fetching after matching identities, unless needed for ordinary relay or local use |
| Only an unverified aggregate hint or manifest is held | Fetch policy | Do not suppress ordinary transaction fetching or wait for aggregation |
| Peer without aggregate support connects; some pending transactions lack complete proofs | Recovery policy | Retain already-held proofs within budgets; selective recovery need not fetch the entire pool |
| Same coverage with different proof bytes | Relay policy | Suppress unless the replacement reduces bytes or verification work |
| Blob-carrying type-6 transaction arrives only through a wrapper | Accept | Match cell offers and request cells by transaction hash without fetching omitted proofs; admit after sampling |
| Reorg restores a transaction with omitted proofs | Recovery | Readmit only with current valid coverage or complete proofs |
| Orphaned block aggregate covers the transaction | Recovery | Reuse only if valid under current rules; recheck transaction and retained proofs under the new head |
| Exhausted budgets or rotating node identities | Resource policy | Defer work; global limits still apply |

Client integration must additionally exercise custom-verifier context changes, blob sampling, useful aggregate relay across three or more nodes, mixed-version proof retention, and reorg recovery. Synthetic checks do not establish these behaviors or propagation performance.

## Security Considerations

Verification budgets should account for recursive proofs and retained custom-verifier proofs across wrapper hashes, not just wrapper counts. Clients may prefer peers that previously supplied valid proofs, but this establishes neither trust nor exemption from limits. Manifest processing and reconstruction also consume bounded resources. Fee floors do not prevent unpaid verification of transactions that never land.

Request deadlines limit withholding. Validation before relay adds latency at each hop; propagation within the aggregation interval requires measurement. EIP-8070's blobpool safeguards apply. Retaining individual proofs for peers without aggregate transport consumes additional, locally bounded storage.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
