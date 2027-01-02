#!/usr/bin/env python3
"""Aggregate-only wire checks, not core execution or proof verification.

Requires pycryptodome and rlp. --write refreshes the checked-in encoding vectors.
Core encoding, identifiers and the native verifier address use the legacy fixture
pinned in README.md; this is not an SSZ-conformance or transaction-execution suite.
"""
import json
import sys
from copy import deepcopy
from pathlib import Path
from encoding import (h, rlp, uint, transaction, transaction_parts, transaction_id,
                      encode_transaction, dependencies, normalize, FRAME_TX_TYPE, NATIVE, NATIVE_GAS,
                      signature_hash, validate_aggregate_transaction, NATIVE_PROOF_BYTES,
                      PROOF_COMMIT_FLAG, provide_fixture_hash, aggregatable,
                      reply_for, wrappers_response, expect_error)

MAX_WRAPPER_BYTES = 2**21
MAX_ANNOUNCEMENTS = 64
MAX_ANNOUNCEMENT_BYTES = 6787
MAX_REQUESTS = 32
MAX_DEPENDENCY_PROOF_BYTES = 2**20
# Sample core capacity for boundary tests, not a transport constant.
FIXTURE_MAX_AGGREGATED_DEPS = 256
LEANVM_AGGREGATION_VERSION = 1


def fixture_aggregate(complete):
    # Supply the hash from a complete fixture, not a stripped-proof hashing rule.
    aggregate = normalize(complete)
    provide_fixture_hash(aggregate, transaction_id(complete))
    return aggregate


def make_wrapper(nonces=(0, 1), blob=False):
    txs = sorted([fixture_aggregate(transaction(n, blob)) for n in nonces], key=transaction_id)
    deps = sorted(set(d for tx in txs for d in dependencies(tx)))
    return [txs, deps, b"synthetic aggregate proof"]


def coverage(item):
    return h(b"".join(item[1])), h(b"".join(transaction_id(tx) for tx in item[0]))


def announce(item):
    body = rlp(item)
    return [len(body), h(body), *coverage(item), blob_flags(item)]


def blob_flags(item):
    return int(any(transaction_parts(tx)[0][5] for tx in item[0]))


def check_announcement_size(payload):
    assert len(payload) <= MAX_ANNOUNCEMENT_BYTES, "announcement bytes"


def check_announcements(entries):
    assert 1 <= len(entries) <= MAX_ANNOUNCEMENTS, "announcement count"
    for entry in entries:
        assert isinstance(entry, list) and len(entry) == 5, "announcement fields"
        length, digest, deps_hash, tx_list_hash, flags = entry
        assert type(length) is int and 1 <= length <= MAX_WRAPPER_BYTES, "announcement length"
        assert all(isinstance(v, bytes) and len(v) == 32 for v in entry[1:4]), "announcement hash"
        assert type(flags) is int and flags in (0, 1), "announcement flags"
    assert [e[1] for e in entries] == sorted(set(e[1] for e in entries)), "announcement order"
    check_announcement_size(rlp(entries))


def check_request(request_id, requested, compact=0):
    assert type(request_id) is int and 0 <= request_id < 2**64, "request id"
    assert type(compact) is int and compact in (0, 1), "compact flag"
    assert 1 <= len(requested) <= MAX_REQUESTS, "request count"
    assert all(isinstance(v, bytes) and len(v) == 32 for v in requested), "request hash"
    assert len(set(requested)) == len(requested), "request duplicates"


def check_shape(item, core_dependencies=dependencies):
    assert isinstance(item, list) and len(item) == 3, "wrapper fields"
    txs, deps, proof = item
    assert isinstance(txs, list) and txs, "wrapper transactions"
    assert isinstance(deps, list) and deps, "wrapper dependencies"
    assert all(isinstance(d, bytes) for d in deps), "dependency encoding"
    assert deps == sorted(set(deps)), "dependency order"
    assert len(deps) <= FIXTURE_MAX_AGGREGATED_DEPS, "aggregate capacity"
    assert isinstance(proof, bytes) and proof, "aggregate proof"
    assert len(proof) <= MAX_DEPENDENCY_PROOF_BYTES, "proof size"
    expected = set()
    for tx in txs:
        validate_aggregate_transaction(tx)
        mapped = core_dependencies(tx)
        assert mapped, "uncovered transaction"
        expected.update(mapped)
    assert deps == sorted(expected), "dependency union"
    hashes = [transaction_id(tx) for tx in txs]
    assert hashes == sorted(set(hashes)), "transaction order"
    assert len(rlp(item)) <= MAX_WRAPPER_BYTES, "wrapper size"


def compact(item):
    return [[[h(tx)] if len(rlp([h(tx)])) < len(rlp(tx)) else tx for tx in item[0]], *item[1:]]


def reconstruct(item, flag, cache, length):
    assert isinstance(item, list) and len(item) == 3, "wrapper fields"
    assert isinstance(item[0], list), "wrapper transactions"
    assert 1 <= len(rlp(item)) <= length <= MAX_WRAPPER_BYTES, "wrapper length"
    txs = []
    missing = False
    size = len(rlp(item))
    for entry in item[0]:
        if isinstance(entry, list):
            assert flag == 1, "reference in full response"
            assert len(entry) == 1 and isinstance(entry[0], bytes) and len(entry[0]) == 32, "encoding reference"
            tx = cache.get(entry[0])
            if tx is None:
                missing = True
                continue
            assert isinstance(tx, bytes) and h(tx) == entry[0], "encoding hash"
            assert len(rlp(entry)) < len(rlp(tx)), "reference size"
            size += len(rlp(tx)) - len(rlp(entry))
            assert size <= length, "wrapper length"
        else:
            assert isinstance(entry, bytes), "transaction encoding"
            tx = entry
        txs.append(tx)
    if missing:
        return None
    result = [txs, *item[1:]]
    assert len(rlp(result)) <= length, "wrapper length"
    return result


def check_response(request_id, requested, announcements, reply, flag=0, cache=None, manifests=None, verify=None, verify_retained=None):
    assert isinstance(reply, list) and len(reply) == 2 and isinstance(reply[1], list), "response fields"
    assert reply[0] == request_id, "response id"
    positions = {v: i for i, v in enumerate(requested)}
    previous = -1
    missing = []
    for entry in reply[1]:
        assert isinstance(entry, list) and len(entry) == 2, "response entry"
        digest, wire = entry
        assert isinstance(digest, bytes) and digest in positions, "response hash"
        assert positions[digest] > previous, "response order"
        previous = positions[digest]
        length, _, deps_hash, tx_list_hash, flags = announcements[digest]
        item = reconstruct(wire, flag, cache or {}, length)
        if item is None:
            missing.append(digest)
            continue
        assert h(rlp(item)) == digest, "response hash"
        assert len(rlp(item)) == length, "announced length"
        check_shape(item)
        assert coverage(item) == (deps_hash, tx_list_hash), "coverage hint"
        assert blob_flags(item) == flags, "blob hint"
        if manifests and digest in manifests:
            assert manifests[digest] == [transaction_id(tx) for tx in item[0]], "manifest mismatch"
        if verify_retained:
            assert verify_retained(item), "retained proof verification"
        if verify:
            assert verify(item), "proof verification"
    return missing


def manifest(item):
    return [h(rlp(item)), [transaction_id(tx) for tx in item[0]]]


def check_manifests(request_id, requested, announcements, reply):
    assert reply[0] == request_id, "response id"
    previous = -1
    positions = {v: i for i, v in enumerate(requested)}
    for digest, hashes in reply[1]:
        assert digest in positions, "response hash"
        assert positions[digest] > previous, "response order"
        previous = positions[digest]
        assert isinstance(hashes, list) and hashes, "manifest hashes"
        assert all(isinstance(v, bytes) and len(v) == 32 for v in hashes), "manifest hash"
        assert hashes == sorted(set(hashes)), "manifest order"
        assert len(rlp(hashes)) < announcements[digest][0], "manifest size"
        assert h(b"".join(hashes)) == announcements[digest][3], "manifest hash"


def main():
    items = [make_wrapper(), make_wrapper((2,), True)]
    check_core_defined_dependencies(items[0])
    announcements = {announce(w)[1]: announce(w) for w in items}
    requested = list(announcements)
    vectors = {}
    for name, item in zip(("aggregate", "mixed_blob"), items):
        check_shape(item)
        vectors[name] = {
            "wrapper_rlp": rlp(item).hex(), "announcement_rlp": rlp(announce(item)).hex(),
            "response_rlp": rlp(reply_for(7, [item])).hex(),
            "compact_response_rlp": rlp([7, [[h(rlp(item)), compact(item)]]]).hex(),
            "manifest_response_rlp": rlp([9, [manifest(item)]]).hex(),
            "pooled_transaction": transaction(2 if name == "mixed_blob" else 0, name == "mixed_blob").hex(),
            "transaction_hashes": [transaction_id(tx).hex() for tx in item[0]],
        }
    announcement_vectors = [{"announcement_rlp": rlp(e).hex(), "wrapper_hash": e[1].hex()}
                            for e in announcements.values()]
    for filename, expected in (("wrapper-vectors.json", vectors), ("announcement-vectors.json", announcement_vectors)):
        path = Path(__file__).with_name(filename)
        if "--write" in sys.argv:
            path.write_text(json.dumps(expected, indent=2) + "\n")
        assert json.loads(path.read_text()) == expected
    maximum = [[MAX_WRAPPER_BYTES, uint(i, 32), bytes(32), bytes(32), 1] for i in range(64)]
    check_announcements(maximum)
    assert len(rlp(maximum)) == MAX_ANNOUNCEMENT_BYTES
    expect_error("announcement bytes", check_announcement_size, bytes(MAX_ANNOUNCEMENT_BYTES + 1))
    expect_error("announcement count", check_announcements, [])
    expect_error("announcement count", check_announcements, maximum + maximum[:1])
    expect_error("announcement order", check_announcements, maximum[::-1])
    expect_error("announcement fields", check_announcements, [[1, *maximum[0]]])
    expect_error("announcement fields", check_announcements, [maximum[0][:-1]])
    for flags in (-1, 2, 128, 256, b"\x01"):
        expect_error("announcement flags", check_announcements, [[*maximum[0][:-1], flags]])
    expect_error("announcement length", check_announcements, [[MAX_WRAPPER_BYTES + 1, *maximum[0][1:]]])
    for flag in (0, 1):
        check_request(7, requested, flag)
        check_response(7, requested, announcements, reply_for(7, items), flag)
    expect_error("compact flag", check_request, 7, requested, 2)
    expect_error("request count", check_request, 7, [uint(i, 32) for i in range(33)])
    expect_error("request duplicates", check_request, 7, requested[:1] * 2)
    for returned in ([], items[:1], items[1:]):
        check_response(7, requested, announcements, reply_for(7, returned))
    expect_error("response order", check_response, 7, requested, announcements, reply_for(7, items[::-1]))
    expect_error("response order", check_response, 7, requested, announcements, reply_for(7, items[:1] * 2))
    expect_error("response id", check_response, 7, requested, announcements, reply_for(8, items))
    expect_error("response hash", check_response, 7, requested, announcements, [7, [[bytes(32), items[0]]]])
    # Complete-form hashes follow EIP-8141; aggregate hashes are explicit test inputs.
    raw = transaction()
    normal = normalize(raw)
    assert transaction_id(normal) == transaction_id(raw)  # Supplied by the fixture adapter.
    assert h(raw) != h(normal)
    assert signature_hash(transaction_parts(raw)[0]) == signature_hash(transaction_parts(normal)[0])
    body, sidecar = transaction_parts(raw)
    body[3][0][5] = body[3][0][5][:64] + b"x" * NATIVE_PROOF_BYTES
    changed = encode_transaction(body, sidecar)
    assert transaction_id(changed) != transaction_id(raw)
    assert signature_hash(body) == signature_hash(transaction_parts(raw)[0])
    assert normalize(changed) == normal
    # The current stripped encoding cannot distinguish these complete witnesses.
    # Do not silently choose an identity or claim this gap is resolved.
    expect_error("ambiguous stripped transaction hash", fixture_aggregate, changed)
    unknown = normalize(transaction(999))
    expect_error("stripped transaction hash unavailable", transaction_id, unknown)
    assert len(dependencies(normal)) == 1  # Repeated claim, two stripped frames.
    assert isinstance(transaction_parts(normal)[0][3][0][5], list)
    # Omitted proof lengths determine the complete pooled size, including RLP prefixes.
    for blob in (False, True):
        complete = transaction(128, blob)
        body, sidecar = transaction_parts(normalize(complete))
        for frame in body[3]:
            if isinstance(frame[5], list):
                claim, proof_length = frame[5]
                frame[5] = claim + bytes(int.from_bytes(proof_length, "big"))
        assert len(encode_transaction(body, sidecar)) == len(complete)
    # All references can be resolved from independently received pooled transactions.
    cache = {h(normalize(transaction(n))): normalize(transaction(n)) for n in (0, 1)}
    wire = [7, [[requested[0], compact(items[0])]]]
    assert not check_response(7, requested, announcements, wire, 1, cache)
    assert check_response(7, requested, announcements, wire, 1, {}) == requested[:1]
    expect_error("reference in full response", check_response, 7, requested, announcements, wire, 0, cache)
    wrong_cache = {k: b"wrong" for k in cache}
    expect_error("encoding hash", check_response, 7, requested, announcements, wire, 1, wrong_cache)
    expect_error("wrapper length", reconstruct, compact(items[0]), 1, cache, len(rlp(compact(items[0]))))
    expect_error("wrapper length", reconstruct, items[0], 0, {}, MAX_WRAPPER_BYTES + 1)
    # Retained proofs affect witness_hash; cell-proof variants only bind wire identity.
    for raw, field, item in ((transaction(), "retained", items[0]), (transaction(2, True), "blob", items[1])):
        body, sidecar = transaction_parts(raw)
        if field == "retained":
            body[3][2][5] = body[3][2][5][:64] + b"else"
        else:
            sidecar[2][0] = bytes([1]) * 48
        changed = fixture_aggregate(encode_transaction(body, sidecar))
        assert (transaction_id(changed) == transaction_id(raw)) == (field == "blob")
        assert h(changed) != h(normalize(raw))
        # Compact reconstruction uses exact bytes, not pool equivalence.
        local_cache = {h(tx): tx for tx in item[0]}
        del local_cache[h(normalize(raw))]
        local_cache[h(changed)] = changed
        digest = h(rlp(item))
        assert check_response(7, [digest], announcements,
                              [7, [[digest, compact(item)]]], 1, local_cache) == [digest]
        assert not check_response(8, [digest], announcements, reply_for(8, [item]))
    for mutation, reason in (("count", "stripped proof encoding"), ("covered", "stripped proof encoding"), ("missing", "nonaggregatable stripped frame")):
        item = deepcopy(items[0])
        body, sidecar = transaction_parts(item[0][0])
        if mutation == "count":
            body[3][0][5].append(b"extra")
        elif mutation == "covered":
            body[3][0][5] = body[3][0][5][0] + bytes(NATIVE_PROOF_BYTES)
        else:
            body[3][2][5] = [body[3][2][5][:64], 4]
        item[0][0] = encode_transaction(body, sidecar)
        expect_error(reason, check_shape, item)
    calls = []
    def invalid(item):
        calls.append(item)
        return False
    false = deepcopy(announcements)
    false[requested[0]][2] = bytes(32)
    expect_error("coverage hint", check_response, 7, requested, false, reply_for(7, items[:1]), 0, None, None, invalid)
    assert not calls
    # Incorrect flags fail before either proof check, in both directions.
    for digest, item in zip(requested, items):
        false = deepcopy(announcements)
        false[digest][4] ^= 1
        expect_error("blob hint", check_response, 7, [digest], false,
                     reply_for(7, [item]), 0, None, None, invalid, invalid)
    assert not calls
    assert [blob_flags(item) for item in items] == [0, 1]
    mixed_txs = sorted(items[0][0] + items[1][0], key=transaction_id)
    mixed = [mixed_txs, sorted(set(d for tx in mixed_txs for d in dependencies(tx))), items[0][2]]
    entry = announce(mixed)
    assert entry[4] == 1
    check_response(7, [entry[1]], {entry[1]: entry}, reply_for(7, [mixed]))
    expect_error("proof verification", check_response, 7, requested, announcements, reply_for(7, items[:1]), 0, None, None, invalid)
    calls.clear()
    expect_error("retained proof verification", check_response, 7, requested, announcements,
                 reply_for(7, items[:1]), 0, None, None, invalid, lambda _: False)
    assert not calls  # A cheap retained-proof failure prevents STARK verification.
    manifests = [9, [manifest(w) for w in items]]
    check_manifests(9, requested, announcements, manifests)
    expect_error("response order", check_manifests, 9, requested, announcements, [9, manifests[1][::-1]])
    bad = deepcopy(manifests)
    bad[1][0][1].reverse()
    expect_error("manifest order", check_manifests, 9, requested, announcements, bad)
    expect_error("manifest mismatch", check_response, 7, requested, announcements, reply_for(7, items[:1]), 0, None, {requested[0]: [bytes(32)]})
    alternative = [*items[0][:2], b"another proof"]
    assert coverage(alternative) == coverage(items[0]) and announce(alternative)[1] != requested[0]
    # Soft response overshoot keeps the final wrapper complete.
    large = [items[0][0], items[0][1], bytes(2**20)]
    packed = wrappers_response(7, [rlp(large)] * 3)
    assert packed == rlp(reply_for(7, [large] * 2))
    check_followup_cases(items, announcements, requested)
    check_proof_vectors()
    print(f"aggregate-only vectors passed; maximum announcement {len(rlp(maximum))} bytes; "
          "legacy transaction fixture only; SSZ conformance and cryptographic verification not run")


def check_core_defined_dependencies(item):
    # A test-only, self-delimiting codec exercises opaque, variable-length entries.
    # It is not a proposed core encoding and no cryptographic proof binds it here.
    claim = b"same claim"
    entries = sorted({rlp([claim, len(proof), h(proof)])
                      for proof in (b"a", b"b", b"a" * 256)})
    assert len(entries) == 3 and len({len(d) for d in entries}) == 2
    sample_core = lambda tx: entries
    wrapper = [item[0], entries, item[2]]
    check_shape(wrapper, sample_core)
    deps_hash, _ = coverage(wrapper)
    assert deps_hash == h(b"".join(entries))
    assert deps_hash != h(rlp(entries))
    check_announcements([announce(wrapper)])
    expect_error("dependency union", check_shape,
                 [item[0], entries[:1], item[2]], sample_core)
    for invalid in (entries[::-1], entries + entries[-1:]):
        expect_error("dependency order", check_shape,
                     [item[0], invalid, item[2]], sample_core)
    expect_error("dependency encoding", check_shape,
                 [item[0], [[entries[0]]], item[2]], sample_core)


def relay_eligible(admitted, pending, rejected, skipped=0, useful=True):
    eligible = admitted + pending
    return useful and eligible > 0 and eligible >= rejected


def check_followup_cases(items, announcements, requested):
    # The soft packing target does not create a second hard response bound.
    # This response exceeds 4 MiB plus framing but is below eth/RLPx limits.
    large = []
    for i in range(3):
        body, sidecar = transaction_parts(transaction(100 + i))
        body[3][2][5] = body[3][2][5][:64] + b"x" * 600_000
        tx = fixture_aggregate(encode_transaction(body, sidecar))
        large.append([[tx], dependencies(tx), bytes([i]) * MAX_DEPENDENCY_PROOF_BYTES])
    large_announcements = {announce(w)[1]: announce(w) for w in large}
    reply = reply_for(12, large)
    assert 2 * MAX_WRAPPER_BYTES + 4096 < len(rlp(reply)) < 10 * 2**20
    check_response(12, list(large_announcements), large_announcements, reply)
    # Duplicate hashes are malformed in both request message types.
    for compact_flag in (0, 1):
        expect_error("request duplicates", check_request, 9, requested[:1] * 2, compact_flag)
    # A cache miss is retried with a NEW id; an old response must not satisfy it.
    compact_reply = [7, [[requested[0], compact(items[0])]]]
    assert check_response(7, requested, announcements, compact_reply, 1, {}) == requested[:1]
    fresh_id = 8
    check_request(fresh_id, requested[:1], 0)
    check_response(fresh_id, requested[:1], announcements, reply_for(fresh_id, items[:1]))
    expect_error("response id", check_response, fresh_id, requested[:1], announcements, reply_for(7, items[:1]))
    for args, expected in [((1, 0, 1), True), ((1, 0, 2), False),
                           ((0, 0, 1), False), ((0, 3, 0), True),
                           ((0, 2, 2), True), ((0, 0, 0), False),
                           ((1, 0, 0, 10), True), ((0, 1, 0, 10), True),
                           ((0, 0, 0, 10), False)]:
        assert relay_eligible(*args) == expected
    assert not relay_eligible(0, 3, 0, useful=False)
    # The per-transaction 16-dependency policy is not a wrapper-union cap.
    check_shape(make_wrapper(range(17)))
    check_shape(make_wrapper(range(FIXTURE_MAX_AGGREGATED_DEPS)))
    expect_error("aggregate capacity", check_shape, make_wrapper(range(FIXTURE_MAX_AGGREGATED_DEPS + 1)))
    expect_error("proof size", check_shape, [*items[0][:2], bytes(MAX_DEPENDENCY_PROOF_BYTES + 1)])
    # Proof-frame mapping sorts by MESSAGE then KEY after zero-message resolution.
    raw = transaction()
    body, sidecar = transaction_parts(raw)
    k1, k2, m1, m2 = [uint(i, 32) for i in (1, 2, 3, 4)]
    a, b = deepcopy(body[3][0]), deepcopy(body[3][1])
    a[5] = k1 + m2 + bytes(NATIVE_PROOF_BYTES)
    b[5] = k2 + m1 + bytes(NATIVE_PROOF_BYTES)
    body[3] = [a, b, deepcopy(a)]
    encoded = normalize(encode_transaction(body, sidecar))
    assert len(transaction_parts(encoded)[0][3]) == 3
    assert dependencies(encoded) == [uint(0x10, 32) + m1 + k2, uint(0x10, 32) + m2 + k1]
    body[3] = [a]
    a[5] = k1 + bytes(32) + bytes(NATIVE_PROOF_BYTES)
    encoded = encode_transaction(body, sidecar)
    assert dependencies(encoded)[0][32:64] == signature_hash(transaction_parts(encoded)[0])
    assert dependencies(encoded) == dependencies(normalize(encoded))
    # Committed proofs remain inline and bind both hashes.
    body, sidecar = transaction_parts(raw)
    body[3][0][1] = uint(PROOF_COMMIT_FLAG, 1)
    before = encode_transaction(body, sidecar)
    normalized = normalize(before)
    assert isinstance(transaction_parts(normalized)[0][3][0][5], bytes)
    body[3][0][5] = body[3][0][5][:64] + b"z" * NATIVE_PROOF_BYTES
    after = encode_transaction(body, sidecar)
    assert transaction_id(before) != transaction_id(after)
    assert signature_hash(transaction_parts(before)[0]) != signature_hash(body)
    body[3][0][5] = [body[3][0][5][:64], NATIVE_PROOF_BYTES]
    expect_error("nonaggregatable stripped frame", validate_aggregate_transaction,
                 encode_transaction(body, sidecar))
    for flag in (1, 2, 4, 16, 32, 255):
        body, sidecar = transaction_parts(raw)
        body[3][0][1] = uint(flag, 1)
        assert not aggregatable(body[3][0])
        expect_error("proof frame flags", validate_aggregate_transaction,
                     normalize(encode_transaction(body, sidecar)))
    for gas, expected in ((13200, False), (13299, False), (13300, True), (13301, True)):
        body, sidecar = transaction_parts(raw)
        body[3][0][3][0] = uint(gas, 2)
        assert aggregatable(body[3][0]) == expected
        validate_aggregate_transaction(normalize(encode_transaction(body, sidecar)))
    # Empty blob LIST is canonical; empty byte string is malformed.
    body, sidecar = transaction_parts(items[1][0][0])
    sidecar[0] = b""
    expect_error("blob data elision", transaction_parts, encode_transaction(body, sidecar))
    # A manifest's byte comparison concerns its hash list only.
    hashes = [transaction_id(tx) for tx in items[0][0]]
    fake = dict(announcements)
    fake[requested[0]] = [len(rlp(hashes)), *announcements[requested[0]][1:]]
    expect_error("manifest size", check_manifests, 9, requested[:1], fake, [9, [manifest(items[0])]])
    # Sampling can start from the aggregate form; no raw proofs are needed for its key.
    txhash = transaction_id(items[1][0][0])
    assert txhash == transaction_id(transaction(2, True))
    mask = bytes([1]) + bytes(15)
    cell_request = [10, [txhash], mask]
    cell_response = [10, [txhash], [[bytes(2048)]], mask]
    assert len(cell_request) == 3 and len(cell_response) == 4
    assert cell_request[1] == cell_response[1] and txhash != requested[1]
    # Model the provider gate separately from cryptographic cell verification.
    is_provider = lambda payload_valid, is_blob, mask: payload_valid and is_blob and any(mask)
    assert not is_provider(False, True, mask)
    assert not is_provider(True, False, mask)
    assert is_provider(True, True, mask)


def proof_wrapper(deps, proof, signature):
    assert len(deps) == 1 and deps[0][:32] == uint(0x10, 32)
    dep = deps[0]
    txs = []
    for nonce in (0, 1):
        # Explicit message preserves the already-proven claim. These transaction
        # envelopes test transport, not account authorization or execution.
        frame = [4, 0, NATIVE, [NATIVE_GAS, 0], 0, dep[64:] + dep[32:64] + signature]
        body = [82880, nonce, bytes(20), [frame], [1, 1], []]
        txs.append(encode_transaction(body, []))
    return [sorted([fixture_aggregate(tx) for tx in txs], key=transaction_id), deps, proof], txs


def generate_proof_vectors():
    """Prove the leanVM aggregate vector with py-lean-pq 0.19.2."""
    import hashlib
    import py_lean_pq
    assert py_lean_pq.PROTOCOL_VERSION == LEANVM_AGGREGATION_VERSION
    seed = h(b"eip-8437 proof vector key")
    key = py_lean_pq.SphincsSecretKey.from_seed(seed)
    msg = h(b"eip-8437 proof vector message")
    signature = key.sign(msg)
    proof = py_lean_pq.aggregate(sphincs=[(key.public_key, msg, signature)]).to_bytes()
    claims = [(key.public_key, msg)]
    py_lean_pq.Aggregate.from_bytes(proof, sphincs_claims=claims)
    offset = len(proof) // 2
    bad_proof = bytearray(proof)
    bad_proof[offset] ^= 1
    try:
        py_lean_pq.Aggregate.from_bytes(bytes(bad_proof), sphincs_claims=claims)
    except py_lean_pq.LeanPqError:
        pass
    else:
        raise AssertionError("mutated proof verified")
    deps = [uint(0x10, 32) + msg + key.public_key]
    item, complete = proof_wrapper(deps, proof, signature)
    data = {
        "scope": "Genuine proof with proof-frame envelopes; not transaction-execution vectors.",
        "verifier": {
            "aggregation": "leanVM generic signature aggregation",
            "protocol_version": LEANVM_AGGREGATION_VERSION,
            "package": "py-lean-pq",
            "version": "0.19.2",
            "repository": "https://github.com/leanEthereum/leanVM",
            "tag": "bindings-v0.19.2",
            "commit": "17cb5cc6bb9af2321cfff3a50ccbeaf612e0113b",
        },
        "source": {"generator": "check_vectors.py --generate-proof-vectors", "lean_sphincs_seed": seed.hex()},
        "lean_sphincs_verifier_address": NATIVE.hex(),
        "proof_sha256": hashlib.sha256(proof).hexdigest(),
        "statement_triples": [d.hex() for d in deps],
        "complete_transactions": [tx.hex() for tx in complete],
        "vectors": [
            {"name": "aggregate", "outcome": "proof-valid", "body": rlp(item).hex(), "announcement_rlp": rlp(announce(item)).hex()},
            {"name": "corrupted-proof", "outcome": "validation-failure", "of": "aggregate",
             "proof_byte_offset": offset, "xor": 1,
             "announcement_rlp": rlp(announce([item[0], deps, bytes(bad_proof)])).hex()},
        ],
    }
    Path(__file__).with_name("proof-vectors.json").write_text(json.dumps(data, indent=2) + "\n")


def check_proof_vectors():
    import hashlib
    from rlp import decode
    data = json.loads(Path(__file__).with_name("proof-vectors.json").read_text())
    valid, mutated = data["vectors"]
    item = decode(bytes.fromhex(valid["body"]), strict=True)
    assert data["lean_sphincs_verifier_address"] == NATIVE.hex()
    assert [d.hex() for d in item[1]] == data["statement_triples"]
    assert hashlib.sha256(item[2]).hexdigest() == data["proof_sha256"]
    txs = sorted([fixture_aggregate(bytes.fromhex(tx)) for tx in data["complete_transactions"]],
                 key=transaction_id)
    if "--write" in sys.argv:
        assert sorted(item[0]) == sorted(txs)
        item[0] = txs
        valid["body"] = rlp(item).hex()
    assert item[0] == txs
    check_shape(item)
    changed = bytearray(item[2])
    changed[mutated["proof_byte_offset"]] ^= mutated["xor"]
    bad = [item[0], item[1], bytes(changed)]
    assert coverage(item) == coverage(bad)
    if "--write" in sys.argv:
        # Refresh transport metadata only; never regenerate or modify the proof.
        valid["announcement_rlp"] = rlp(announce(item)).hex()
        mutated["announcement_rlp"] = rlp(announce(bad)).hex()
        Path(__file__).with_name("proof-vectors.json").write_text(json.dumps(data, indent=2) + "\n")
    assert rlp(announce(item)).hex() == valid["announcement_rlp"]
    assert rlp(announce(bad)).hex() == mutated["announcement_rlp"]
    # Both objects pass transport matching. A client must run the pinned proof
    # verifier to obtain the recorded proof outcomes; this script does not.
    for value in (item, bad):
        entry = announce(value)
        check_response(11, [entry[1]], {entry[1]: entry}, reply_for(11, [value]))


if __name__ == "__main__":
    if "--generate-proof-vectors" in sys.argv:
        generate_proof_vectors()
    main()
