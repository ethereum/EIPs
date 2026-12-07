from remerkleable.tree import Hasher

from ssz_signing import DomainType, compute_ssz_sig_hash
from ssz_types import (
    FRAME_TX_TYPE, PROOF, PROOF_COMMIT_FLAG,
    CommittedProofFrame, Hash32, ProofFrame, Receipt, Transaction,
)

DOMAIN_FRAME_TX = DomainType('0x06000008')

keccak256 = Hasher.keccak256


def compute_sig_hash(tx: Transaction) -> Hash32:
    return Hash32(compute_ssz_sig_hash(tx.payload, DOMAIN_FRAME_TX, Hasher.keccak256))


def compute_tx_hash(tx: Transaction) -> Hash32:
    return Hash32(keccak256(bytes([FRAME_TX_TYPE]) + tx.hash_tree_root()))


def transaction_trie_value(tx: Transaction) -> bytes:
    return bytes([FRAME_TX_TYPE]) + tx.hash_tree_root()


def receipt_trie_value(receipt: Receipt) -> bytes:
    return bytes([FRAME_TX_TYPE]) + receipt.hash_tree_root()


def validate_ssz_form(tx: Transaction, tx_payload: bytes):
    # The rules that tie a `Transaction` to the EIP-2718 `TransactionPayload` it was decoded from,
    # its frames to their options, and its proofs to their frames.
    assert tx.encode_bytes() == tx_payload

    frames = [frame.data() for frame in tx.payload.data().frames]
    assert len(tx.proofs) == len([frame for frame in frames if frame.mode == PROOF])
    for i, frame in enumerate(frames):
        assert isinstance(frame, (ProofFrame, CommittedProofFrame)) == (frame.mode == PROOF)
        if frame.mode == PROOF:
            # Proof frames lead the frame list, so `tx.proofs[i]` is the proof of `tx.frames[i]`.
            assert i == 0 or frames[i - 1].mode == PROOF
            assert isinstance(frame, CommittedProofFrame) == bool(frame.flags & PROOF_COMMIT_FLAG)
            assert len(tx.proofs[i]) == frame.proof_length
            if isinstance(frame, CommittedProofFrame):
                assert tx.proofs[i].hash_tree_root() == frame.proof_root
