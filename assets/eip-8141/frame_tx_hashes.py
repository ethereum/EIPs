from dataclasses import dataclass, field
from hashlib import new as new_hash, shake_256
from typing import Sequence

BYTES_PER_CHUNK = 40
FRAME_TX_TYPE = 0x06
MAX_TOPICS_PER_LOG = 4
PROOF = 3

DOMAIN_FRAME_TX = bytes.fromhex('06000008')
SHAKE256_320_SSZ_SIGNING_PREFIX = b'\x81'


@dataclass
class FrameLimits:
    execution: int
    state: int


@dataclass
class Frame:
    mode: int
    flags: int
    target: bytes
    limits: FrameLimits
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
    blob_versioned_hashes: Sequence[bytes] = field(default_factory=list)


@dataclass
class Log:
    address: bytes
    topics: Sequence[bytes]
    data: bytes


@dataclass
class FrameReceipt:
    status: int
    gas_used: FrameLimits
    logs: Sequence[Log] = field(default_factory=list)


def hash_nodes(a: bytes, b: bytes) -> bytes:
    assert len(a) <= BYTES_PER_CHUNK and len(b) <= BYTES_PER_CHUNK
    return shake_256(a.ljust(BYTES_PER_CHUNK, b'\x00') + b.ljust(BYTES_PER_CHUNK, b'\x00')).digest(BYTES_PER_CHUNK)


def merkleize(chunks: Sequence[bytes], limit: int) -> bytes:
    assert len(chunks) <= limit and limit & (limit - 1) == 0
    nodes = list(chunks) + [b''] * (limit - len(chunks))
    while len(nodes) > 1:
        nodes = [hash_nodes(nodes[i], nodes[i + 1]) for i in range(0, len(nodes), 2)]
    return nodes[0].ljust(BYTES_PER_CHUNK, b'\x00')


def merkleize_progressive(chunks: Sequence[bytes], num_leaves: int = 1) -> bytes:
    if len(chunks) == 0:
        return bytes(BYTES_PER_CHUNK)
    return hash_nodes(
        merkleize(chunks[:num_leaves], num_leaves),
        merkleize_progressive(chunks[num_leaves:], num_leaves * 4),
    )


def mix_in_length(root: bytes, length: int) -> bytes:
    return hash_nodes(root, length.to_bytes(32, 'little'))


def mix_in_active_fields(root: bytes, active_fields: Sequence[int]) -> bytes:
    bits = sum(bit << i for i, bit in enumerate(active_fields))
    return hash_nodes(root, bits.to_bytes(BYTES_PER_CHUNK, 'little'))


def mix_in_selector(root: bytes, selector: int) -> bytes:
    return hash_nodes(root, bytes([selector]))


def uint_root(value: int, size: int) -> bytes:
    return value.to_bytes(size, 'little')


def byte_list_root(data: bytes) -> bytes:
    chunks = [data[i:i + BYTES_PER_CHUNK] for i in range(0, len(data), BYTES_PER_CHUNK)]
    return mix_in_length(merkleize_progressive(chunks), len(data))


def list_root(roots: Sequence[bytes]) -> bytes:
    return mix_in_length(merkleize_progressive(roots), len(roots))


def progressive_container_root(field_roots: Sequence[bytes]) -> bytes:
    return mix_in_active_fields(merkleize_progressive(field_roots), [1] * len(field_roots))


def gas_amounts_root(amounts: FrameLimits) -> bytes:
    return progressive_container_root([uint_root(amounts.execution, 8), uint_root(amounts.state, 8)])


def claim_length(data: bytes) -> int:
    assert len(data) >= 2
    k, m = data[:2]
    assert 32 <= k <= 64 and 32 <= m <= 64
    assert len(data) >= 2 + k + m and any(data[2:2 + k])
    return 2 + k + m


def split_proof(frame: Frame) -> tuple:
    if frame.mode != PROOF:
        return frame.data, None
    end = claim_length(frame.data)
    proof = frame.data[end:]
    return frame.data[:end] + len(proof).to_bytes(4, 'big'), proof


def frame_root(frame: Frame) -> bytes:
    data, _ = split_proof(frame)
    basic_frame = progressive_container_root([
        uint_root(frame.mode, 1),
        uint_root(frame.flags, 1),
        frame.target,
        gas_amounts_root(frame.limits),
        uint_root(frame.value, 32),
        byte_list_root(data),
    ])
    return mix_in_selector(basic_frame, 0x01)


def payload_root(tx: FrameTx) -> bytes:
    payload = progressive_container_root([
        uint_root(tx.chain_id, 32),
        list_root([uint_root(key, 32) for key in tx.nonce_keys]),
        uint_root(tx.nonce, 8),
        tx.sender,
        list_root([frame_root(frame) for frame in tx.frames]),
        progressive_container_root([
            uint_root(tx.fees.max_fee, 32),
            uint_root(tx.fees.max_priority_fee_per_gas, 32),
        ]),
        list_root(tx.blob_versioned_hashes),
    ])
    return mix_in_selector(payload, 0x01)


def proofs_root(tx: FrameTx) -> bytes:
    proofs = [proof for _, proof in map(split_proof, tx.frames) if proof is not None]
    return list_root([byte_list_root(proof) for proof in proofs])


def transaction_root(tx: FrameTx) -> bytes:
    return merkleize([payload_root(tx), proofs_root(tx)], 2)


def log_root(log: Log) -> bytes:
    topics = mix_in_length(merkleize(log.topics, MAX_TOPICS_PER_LOG), len(log.topics))
    return merkleize([log.address, topics, byte_list_root(log.data)], 4)


def frame_receipt_root(frame_receipt: FrameReceipt) -> bytes:
    basic_frame_receipt = progressive_container_root([
        uint_root(frame_receipt.status, 1),
        gas_amounts_root(frame_receipt.gas_used),
        list_root([log_root(log) for log in frame_receipt.logs]),
    ])
    return mix_in_selector(basic_frame_receipt, 0x01)


def receipt_root(cumulative_gas_used: int, payer: bytes, frame_receipts: Sequence[FrameReceipt]) -> bytes:
    receipt = progressive_container_root([
        uint_root(cumulative_gas_used, 8),
        payer,
        list_root([frame_receipt_root(frame_receipt) for frame_receipt in frame_receipts]),
    ])
    return mix_in_selector(receipt, 0x01)


def compute_sig_hash_40(tx: FrameTx) -> bytes:
    domain = DOMAIN_FRAME_TX.ljust(BYTES_PER_CHUNK, b'\x00')
    return shake_256(SHAKE256_320_SSZ_SIGNING_PREFIX + payload_root(tx) + domain).digest(40)


def compute_sig_hash(tx: FrameTx) -> bytes:
    return compute_sig_hash_40(tx)[:32]


def compute_tx_hash(tx: FrameTx) -> bytes:
    return new_hash('keccak-256', bytes([FRAME_TX_TYPE]) + payload_root(tx)).digest()


def transaction_trie_value(tx: FrameTx) -> bytes:
    return bytes([FRAME_TX_TYPE]) + transaction_root(tx)


def receipt_trie_value(cumulative_gas_used: int, payer: bytes, frame_receipts: Sequence[FrameReceipt]) -> bytes:
    return bytes([FRAME_TX_TYPE]) + receipt_root(cumulative_gas_used, payer, frame_receipts)
