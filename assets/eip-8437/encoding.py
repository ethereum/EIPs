"""Pinned core fixture for EIP-8437 wire tests, not a core format specification.

transaction_id() uses EIP-8141's hash for complete forms and explicit test inputs for
stripped forms. normalize() supplies the core draft's conversion. See README.md.
No execution or proof checks are performed here.
"""
from hashlib import sha256
from copy import deepcopy
from Crypto.Hash import keccak
from rlp import decode

SOFT_RESPONSE_LIMIT = 2**21
FRAME_TX_TYPE = b"\x06"
CELLS_PER_EXT_BLOB = 128
SYNTHETIC_FRAME_GAS = 100000
PROOF = 4
PROOF_COMMIT_FLAG = 8
NATIVE_PROOF_BYTES = 7740
# Test inputs only: stripped-proof witness_hash reconstruction is not specified.
FIXTURE_TRANSACTION_HASHES = {}

def h(data):
    return keccak.new(digest_bits=256, data=data).digest()

def uint(value, width):
    return value.to_bytes(width, "big")

def rlp(value):
    if isinstance(value, int):
        if value < 0:
            raise ValueError("negative integer")
        return rlp(uint(value, (value.bit_length() + 7) // 8))
    if isinstance(value, list):
        payload = b"".join(rlp(item) for item in value)
        offset = 0xc0
    else:
        payload = value
        offset = 0x80
        if len(payload) == 1 and payload[0] < 0x80:
            return payload
    if len(payload) < 56:
        return bytes([offset + len(payload)]) + payload
    size = uint(len(payload), (len(payload).bit_length() + 7) // 8)
    return bytes([offset + 55 + len(size)]) + size + payload

def pattern(size):
    return (bytes(range(251)) * ((size + 250) // 251))[:size]

def versioned_hash(commitment):
    return b"\x01" + sha256(commitment).digest()[1:]

# LEANSPHINCS_VERIFIER at the pinned implementation revision; not assigned here.
NATIVE = bytes.fromhex("00" * 18 + "81a3")
CUSTOM = bytes.fromhex("22" * 20)
# EIP-8141 040e94a4: warm protocol-verifier entry (100) plus verification (13200).
NATIVE_GAS = 13300

def transaction_body(nonce, commitments=()):
    native = [PROOF, 0, NATIVE, [NATIVE_GAS, 0], 0,
              h(b"key") + h(b"message" + uint(nonce, 4)) + pattern(NATIVE_PROOF_BYTES)]
    custom = [PROOF, 0, CUSTOM, [10000, 0], 0,
              h(b"other key") + h(b"other message") + b"test"]
    return [1, nonce, bytes(20), [native, deepcopy(native), custom], [1, 1],
            [versioned_hash(c) for c in commitments]]

def transaction(nonce=0, blob=False):
    commitments = [bytes([1]) * 48] if blob else []
    sidecar = [[], commitments, [bytes(48)] * CELLS_PER_EXT_BLOB] if blob else []
    return encode_transaction(transaction_body(nonce, commitments), sidecar)

def encode_transaction(body, sidecar):
    return FRAME_TX_TYPE + rlp([body, 1, *sidecar] if sidecar else body)

def transaction_parts(encoded):
    assert isinstance(encoded, bytes) and encoded[:1] == FRAME_TX_TYPE, "transaction envelope"
    parts = decode(encoded[1:], strict=True)
    assert isinstance(parts, list), "transaction body"
    if len(parts) == 5:
        body, version, *sidecar = parts
        assert version == b"\x01", "pooled version"
        assert isinstance(body, list) and len(body) == 6 and body[5], "blob transaction body"
    else:
        body, sidecar = parts, []
        assert len(body) == 6 and body[5] == [], "transaction body"
    if body[5]:
        assert isinstance(sidecar, list) and len(sidecar) == 3, "blob sidecar"
        blobs, commitments, proofs = sidecar
        assert blobs == [], "blob data elision"
        assert len(commitments) == len(body[5]), "commitment count"
        assert all(isinstance(c, bytes) and len(c) == 48 for c in commitments), "commitment encoding"
        assert [versioned_hash(c) for c in commitments] == body[5], "commitment hash"
        assert len(proofs) == len(commitments) * CELLS_PER_EXT_BLOB, "cell proof count"
        assert all(isinstance(p, bytes) and len(p) == 48 for p in proofs), "cell proof encoding"
    return body, sidecar

def transaction_id(encoded):
    body, _ = transaction_parts(encoded)
    frames = [f for f in body[3] if int.from_bytes(f[0], "big") == PROOF]
    if any(isinstance(f[5], list) for f in frames):
        if encoded not in FIXTURE_TRANSACTION_HASHES:
            raise ValueError("stripped transaction hash unavailable")
        return FIXTURE_TRANSACTION_HASHES[encoded]
    witness_hash = h(b"".join(h(f[5][64:]) for f in frames))
    return h(FRAME_TX_TYPE + rlp([signature_hash(body), witness_hash]))

def provide_fixture_hash(encoded, digest):
    assert isinstance(digest, bytes) and len(digest) == 32
    previous = FIXTURE_TRANSACTION_HASHES.get(encoded)
    assert previous is None or previous == digest, "ambiguous stripped transaction hash"
    FIXTURE_TRANSACTION_HASHES[encoded] = digest

def aggregatable(frame):
    data = frame[5]
    if isinstance(data, list):
        claim, proof_length = (data[0], int.from_bytes(data[1], "big")) if len(data) >= 2 else (b"", 0)
    else:
        claim, proof_length = data[:64], len(data) - 64
    return (int.from_bytes(frame[0], "big") == PROOF and frame[2] == NATIVE
            and int.from_bytes(frame[1], "big") == 0
            and len(claim) == 64 and proof_length == NATIVE_PROOF_BYTES
            and int.from_bytes(frame[3][0], "big") >= NATIVE_GAS)

def elided_data(frame):
    data = frame[5]
    if isinstance(data, list):
        return data
    claim, proof = data[:64], data[64:]
    elided = [claim, len(proof)]
    if int.from_bytes(frame[1], "big") & PROOF_COMMIT_FLAG:
        elided.append(h(proof))
    return elided

def signature_hash(body):
    body = deepcopy(body)
    for frame in body[3]:
        if int.from_bytes(frame[0], "big") == PROOF:
            frame[5] = elided_data(frame)
    return h(FRAME_TX_TYPE + rlp(body))

def resolved_claim(frame, body):
    data = frame[5][0] if isinstance(frame[5], list) else frame[5][:64]
    assert len(data) == 64, "claim encoding"
    key, message = data[:32], data[32:]
    assert key != bytes(32), "claim key"
    message = signature_hash(body) if message == bytes(32) else message
    return frame[2], key, message


def dependencies(encoded):
    body = transaction_parts(encoded)[0]
    resolved = [resolved_claim(f, body) for f in body[3] if aggregatable(f)]
    return sorted(set(uint(0x10, 32) + msg + key for _, key, msg in resolved))


def normalize(encoded):
    body, sidecar = transaction_parts(encoded)
    for frame in body[3]:
        if aggregatable(frame):
            frame[5] = elided_data(frame)
    return encode_transaction(body, sidecar)

def validate_aggregate_transaction(encoded):
    body, _ = transaction_parts(encoded)
    for frame in body[3]:
        assert isinstance(frame, list) and len(frame) == 6, "frame encoding"
        if int.from_bytes(frame[0], "big") == PROOF:
            assert int.from_bytes(frame[1], "big") & ~PROOF_COMMIT_FLAG == 0, "proof frame flags"
        data = frame[5]
        if aggregatable(frame):
            assert isinstance(data, list) and len(data) == 2, "stripped proof encoding"
            assert isinstance(data[0], bytes) and len(data[0]) == 64, "claim encoding"
            assert isinstance(data[1], bytes) and (not data[1] or data[1][0] != 0), "proof length encoding"
            assert int.from_bytes(data[1], "big") == NATIVE_PROOF_BYTES, "native proof length"
        else:
            assert isinstance(data, bytes), "nonaggregatable stripped frame"
        if int.from_bytes(frame[0], "big") == PROOF:
            resolved_claim(frame, body)

def reply_for(request_id, wrappers):
    return [request_id, [[h(rlp(item)), item] for item in wrappers]]

def answer_request(request_id, requested, held, announced):
    return wrappers_response(request_id, [held[digest] for digest in requested
                                         if digest in announced and digest in held])

def wrappers_response(request_id, wrappers):
    # A wrapper is embedded as its RLP item: splice its exact bytes into the list.
    served = []
    for wrapper in wrappers:
        if len(splice(request_id, served)) >= SOFT_RESPONSE_LIMIT:
            break
        served.append(wrapper)
    return splice(request_id, served)

def splice(request_id, encoded_items):
    entries = b"".join(rlp_list(rlp(h(item)) + item) for item in encoded_items)
    return rlp_list(rlp(request_id) + rlp_list(entries))

def rlp_list(payload):
    if len(payload) < 56:
        return bytes([0xc0 + len(payload)]) + payload
    size = uint(len(payload), (len(payload).bit_length() + 7) // 8)
    return bytes([0xf7 + len(size)]) + size + payload

def expect_error(reason, fn, *args):
    try:
        fn(*args)
    except (ValueError, AssertionError) as error:
        assert str(error) == reason, (reason, str(error))
        return
    raise AssertionError("accepted invalid input: " + reason)
