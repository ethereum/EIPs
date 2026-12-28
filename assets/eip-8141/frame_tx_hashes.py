from dataclasses import dataclass
from hashlib import shake_256
from typing import Sequence

BYTES_PER_CHUNK = 40
PROOF = 3

DOMAIN_FRAME_TX = bytes.fromhex('06000008')
SHAKE256_320_SSZ_SIGNING_PREFIX = b'\x81'


@dataclass
class FrameGasAmounts:
    execution: int
    state: int


@dataclass
class Frame:
    mode: int
    flags: int
    target: bytes
    limits: FrameGasAmounts
    value: int
    data: bytes


@dataclass
class FrameTxFees:
    max_fee: int
    max_priority_fee_per_gas: int


@dataclass
class FrameTx:
    chain_id: int
    nonce_keys: Sequence[int]
    nonce: int
    sender: bytes
    frames: Sequence[Frame]
    fees: FrameTxFees
    blob_versioned_hashes: Sequence[bytes]


def pad(data: bytes) -> bytes:
    return data.ljust(BYTES_PER_CHUNK, b'\x00')


def hash_nodes(a: bytes, b: bytes) -> bytes:
    assert len(a) == len(b) == BYTES_PER_CHUNK
    return shake_256(a + b).digest(BYTES_PER_CHUNK)


def merkleize(chunks: Sequence[bytes], limit: int) -> bytes:
    nodes = list(chunks) + [pad(b'')] * (limit - len(chunks))
    while len(nodes) > 1:
        nodes = [hash_nodes(nodes[i], nodes[i + 1]) for i in range(0, len(nodes), 2)]
    return nodes[0]


def merkleize_progressive(chunks: Sequence[bytes], num_leaves: int = 1) -> bytes:
    if len(chunks) == 0:
        return pad(b'')
    return hash_nodes(
        merkleize(chunks[:num_leaves], num_leaves),
        merkleize_progressive(chunks[num_leaves:], num_leaves * 4),
    )


def uint_root(value: int, size: int) -> bytes:
    return pad(value.to_bytes(size, 'little'))


def byte_vector_root(data: bytes, size: int) -> bytes:
    assert len(data) == size <= BYTES_PER_CHUNK
    return pad(data)


def progressive_list_root(roots: Sequence[bytes]) -> bytes:
    return hash_nodes(merkleize_progressive(roots), uint_root(len(roots), 32))


def progressive_byte_list_root(data: bytes) -> bytes:
    chunks = [pad(data[i:i + BYTES_PER_CHUNK]) for i in range(0, len(data), BYTES_PER_CHUNK)]
    return hash_nodes(merkleize_progressive(chunks), uint_root(len(data), 32))


def progressive_container_root(field_roots: Sequence[bytes]) -> bytes:
    active_fields = uint_root((1 << len(field_roots)) - 1, BYTES_PER_CHUNK)
    return hash_nodes(merkleize_progressive(field_roots), active_fields)


def compatible_union_root(root: bytes, selector: int) -> bytes:
    return hash_nodes(root, uint_root(selector, 1))


def claim_length(data: bytes) -> int:
    assert len(data) >= 2
    k, m = data[:2]
    assert 32 <= k <= 64 and 32 <= m <= 64
    assert len(data) >= 2 + k + m and any(data[2:2 + k])
    return 2 + k + m


def frame_root(frame: Frame) -> bytes:
    data = frame.data
    if frame.mode == PROOF:
        end = claim_length(frame.data)
        proof = frame.data[end:]
        data = frame.data[:end] + len(proof).to_bytes(4, 'big')
    return compatible_union_root(progressive_container_root([
        uint_root(frame.mode, 1),
        uint_root(frame.flags, 1),
        byte_vector_root(frame.target, 20),
        progressive_container_root([uint_root(frame.limits.execution, 8), uint_root(frame.limits.state, 8)]),
        uint_root(frame.value, 32),
        progressive_byte_list_root(data),
    ]), 0x01)


def payload_root(tx: FrameTx) -> bytes:
    return compatible_union_root(progressive_container_root([
        uint_root(tx.chain_id, 32),
        progressive_list_root([uint_root(key, 32) for key in tx.nonce_keys]),
        uint_root(tx.nonce, 8),
        byte_vector_root(tx.sender, 20),
        progressive_list_root([frame_root(frame) for frame in tx.frames]),
        progressive_container_root([
            uint_root(tx.fees.max_fee, 16),
            uint_root(tx.fees.max_priority_fee_per_gas, 16),
        ]),
        progressive_list_root([byte_vector_root(h, 32) for h in tx.blob_versioned_hashes]),
    ]), 0x01)


def signing_preimage(tx: FrameTx) -> bytes:
    domain = DOMAIN_FRAME_TX + b'\x00' * (BYTES_PER_CHUNK - 4)
    return SHAKE256_320_SSZ_SIGNING_PREFIX + payload_root(tx) + domain


def compute_sig_hash_40(tx: FrameTx) -> bytes:
    return shake_256(signing_preimage(tx)).digest(BYTES_PER_CHUNK)


def compute_sig_hash(tx: FrameTx) -> bytes:
    return compute_sig_hash_40(tx)[:32]


def compute_tx_hash(tx: FrameTx) -> bytes:
    return compute_sig_hash(tx)
