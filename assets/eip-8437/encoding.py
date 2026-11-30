"""Pinned core fixture for EIP-8437 wire tests, not a core format specification.

transaction_hash() supplies this fixture's stable tx-id; normalize() supplies
its complete-to-aggregate conversion. See README.md for the pinned proposal.
No execution or proof checks are performed here.
"""
from hashlib import sha256
from Crypto.Hash import keccak
from rlp import decode

SOFT_RESPONSE_LIMIT = 2**21
FRAME_TX_TYPE = b"\x06"
CELLS_PER_EXT_BLOB = 128
SYNTHETIC_FRAME_GAS = 100000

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

def transaction_body(nonce, commitments=()):
    native = [NATIVE, h(b"key"), h(b"message" + uint(nonce, 4)), 0, 0]
    custom = [CUSTOM, h(b"other key"), h(b"other message"), 10000, 4]
    return [1, nonce, bytes(20), [native, native, custom], [], [1, 1],
            [versioned_hash(c) for c in commitments]]

def transaction(nonce=0, blob=False):
    commitments = [bytes([1]) * 48] if blob else []
    sidecar = [[], commitments, [bytes(48)] * CELLS_PER_EXT_BLOB] if blob else []
    return FRAME_TX_TYPE + rlp([transaction_body(nonce, commitments), 0,
                              [b"signature" * 8, b"signature" * 8, b"test"], sidecar])

def pooled_parts(encoded):
    assert isinstance(encoded, bytes) and encoded[:1] == FRAME_TX_TYPE, "transaction envelope"
    parts = decode(encoded[1:], strict=True)
    assert isinstance(parts, list) and len(parts) == 4, "pooled fields"
    body, version, witnesses, sidecar = parts
    assert isinstance(body, list) and len(body) == 7, "transaction body"
    assert version == b"", "pooled version"
    assert isinstance(witnesses, list) and len(witnesses) == len(body[3]), "witness count"
    assert all(isinstance(w, bytes) for w in witnesses), "witness encoding"
    if body[6]:
        assert isinstance(sidecar, list) and len(sidecar) == 3, "blob sidecar"
        blobs, commitments, proofs = sidecar
        assert blobs == [], "blob data elision"
        assert len(commitments) == len(body[6]), "commitment count"
        assert all(isinstance(c, bytes) and len(c) == 48 for c in commitments), "commitment encoding"
        assert [versioned_hash(c) for c in commitments] == body[6], "commitment hash"
        assert len(proofs) == len(commitments) * CELLS_PER_EXT_BLOB, "cell proof count"
        assert all(isinstance(p, bytes) and len(p) == 48 for p in proofs), "cell proof encoding"
    else:
        assert sidecar == [], "unexpected sidecar"
    return parts

def transaction_hash(encoded):
    return h(FRAME_TX_TYPE + rlp(pooled_parts(encoded)[0]))

def aggregatable(claim):
    # This pinned core fixture aggregates leanSPHINCS only; transport does not
    # select the set of aggregatable verifiers.
    return claim[0] == NATIVE

def resolved_claim(claim, body):
    verifier, key, message, gas, witness_len = claim
    assert len(key) in (0, 20, 32), "claim key length"
    key = (body[2] if key == b"" else key).rjust(32, b"\x00")
    message = message or h(FRAME_TX_TYPE + b"\x00" + rlp(body))
    assert len(message) == 32, "claim message length"
    # Fixed native gas/length are fork parameters; this helper's sorting tests
    # need only the verifier/key/message because their values are constant.
    return verifier, key, message, gas, witness_len


def dependencies(encoded):
    body = pooled_parts(encoded)[0]
    resolved = [resolved_claim(c, body) for c in body[3] if aggregatable(c)]
    return sorted(set(uint(0x10, 32) + msg + key for _, key, msg, _, _ in resolved))


def normalize(encoded):
    body, version, witnesses, sidecar = pooled_parts(encoded)
    return FRAME_TX_TYPE + rlp([body, version,
        [b"" if aggregatable(c) else w for c, w in zip(body[3], witnesses)], sidecar])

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
