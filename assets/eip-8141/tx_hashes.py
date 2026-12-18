from remerkleable.tree import Hasher

from ssz_signing import DomainType, Hash40, compute_ssz_sig_hash
from ssz_types import FRAME_TX_TYPE, PROOF, ExecutionAddress, Hash32, Receipt, Transaction

DOMAIN_FRAME_TX = DomainType('0x06000008')

keccak256 = Hasher.keccak256


def claim_length(data: bytes) -> int:
    assert len(data) >= 2
    k, m = data[:2]
    assert 32 <= k <= 64 and 32 <= m <= 64
    assert len(data) >= 2 + k + m and any(data[2:2 + k])
    return 2 + k + m


def compute_sig_hash_40(tx: Transaction) -> Hash40:
    return compute_ssz_sig_hash(tx.payload, DOMAIN_FRAME_TX)


def compute_sig_hash(tx: Transaction) -> Hash32:
    return Hash32(compute_sig_hash_40(tx)[:32])


def compute_tx_hash(tx: Transaction) -> Hash32:
    return Hash32(keccak256(bytes([FRAME_TX_TYPE]) + tx.hash_tree_root()))


def transaction_trie_value(tx: Transaction) -> bytes:
    return bytes([FRAME_TX_TYPE]) + tx.hash_tree_root()


def receipt_trie_value(receipt: Receipt) -> bytes:
    return bytes([FRAME_TX_TYPE]) + receipt.hash_tree_root()


def validate_ssz_form(tx: Transaction, tx_payload: bytes):
    assert tx.encode_bytes() == tx_payload

    frames = [frame.data() for frame in tx.payload.data().frames]
    assert len(tx.proofs) == len([frame for frame in frames if frame.mode == PROOF])
    for i, frame in enumerate(frames):
        if frame.mode == PROOF:
            assert frame.value == 0
            assert i == 0 or frames[i - 1].mode == PROOF
            assert frame.target != ExecutionAddress()
            end = claim_length(frame.data)
            assert len(frame.data) == end + 4
            assert len(tx.proofs[i]) == int.from_bytes(frame.data[end:], 'big')
