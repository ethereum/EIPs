# The rules of this EIP on the nonce fields of the payload of EIP-8141,
# and the scenarios of `transaction-hash-vectors.json`. Running this file writes the vectors.

from os import path as os_path
from sys import path
from typing import Sequence

# Import the types and vector helpers of EIP-8141

current_dir = os_path.dirname(os_path.realpath(__file__))
path.append(current_dir + '/../eip-8141')

from ssz_types import BasicFrameTransactionPayload, FrameTxFees, Transaction, TransactionPayload  # noqa: E402
from vectors import (  # noqa: E402
    BLOB_VERSIONED_HASH, EMPTY_PROOF, EXPLICIT_PROOF, SENDER_ADDRESS, SIGHASH_PROOF,
    Root, make_partial, make_vector, proof_frame, sender_frame, to_hex, verify_frame, write_vectors,
)

VECTORS_PATH = os_path.join(current_dir, 'transaction-hash-vectors.json')

# `STATE_BYTES_PER_STORAGE_SET` and `CPSB` as EIP-8037 currently sets them
STATE_BYTES_PER_STORAGE_SET = 64
CPSB = 1530

KEYED_NONCE_FIRST_USE_STATE_GAS = STATE_BYTES_PER_STORAGE_SET * CPSB
MAX_NONCE_SEQ = 2**64 - 1
MAX_NONCE_KEYS = 16


def nonce_keys_hash(tx: Transaction) -> Root:
    return Root(tx.payload.data().nonce_keys.hash_tree_root())


def validate_nonce_fields(tx: Transaction):
    # The rules on `nonce_keys` and `nonce_seq` that their types do not give
    payload = tx.payload.data()
    nonce_keys = list(payload.nonce_keys)
    nonce_seq = payload.nonce
    assert len(nonce_keys) <= MAX_NONCE_KEYS
    assert nonce_keys != [] or nonce_seq != MAX_NONCE_SEQ
    assert all(a < b for a, b in zip(nonce_keys, nonce_keys[1:]))


MIXED = dict(
    proofs=[SIGHASH_PROOF, EXPLICIT_PROOF],
    blob_versioned_hashes=[BLOB_VERSIONED_HASH],
    nonce_keys=[128, 2**256 - 1],
    nonce_seq=0,
)

SCENARIOS = {
    'legacy-domain-no-proofs': dict(proofs=[]),
    'single-key-empty-proof': dict(proofs=[EMPTY_PROOF], nonce_keys=[0], nonce_seq=0),
    'mixed': MIXED,
    'different-keys': {**MIXED, 'nonce_keys': [127, 2**256 - 1]},
    'single-use': {**MIXED, 'nonce_seq': MAX_NONCE_SEQ},
    'replace-sighash-proof': {**MIXED, 'proofs': [(1, 0, bytes.fromhex('0002')), EXPLICIT_PROOF]},
    'replace-explicit-proof': {**MIXED, 'proofs': [SIGHASH_PROOF, (2, 3, bytes.fromhex('0001'))]},
}


def frame_transaction(
    proofs: Sequence[tuple],
    blob_versioned_hashes: Sequence[bytes] = (),
    nonce_keys: Sequence[int] = (),
    nonce_seq: int = 7,
) -> Transaction:
    # The first use of a nonce key takes state gas.
    validation_frame = verify_frame(state_gas=200_000) if len(nonce_keys) > 0 else verify_frame()
    return Transaction(
        payload=TransactionPayload(selector=0x01, data=BasicFrameTransactionPayload(
            chain_id=1,
            nonce_keys=list(nonce_keys),
            nonce=nonce_seq,
            sender=SENDER_ADDRESS,
            frames=[proof_frame(*proof) for proof in proofs] + [validation_frame, sender_frame()],
            fees=FrameTxFees(max_fee=10**18, max_priority_fee_per_gas=10**9),
            blob_versioned_hashes=list(blob_versioned_hashes),
        )),
        proofs=[proof for _, _, proof in proofs],
    )


def build_vectors() -> list:
    vectors = []
    for name, scenario in SCENARIOS.items():
        tx = frame_transaction(**scenario)
        vector = make_vector(name, tx)
        vector['nonceKeysHash'] = to_hex(nonce_keys_hash(tx))
        if name == 'mixed':
            vector['partial'] = make_partial(tx)
        vectors.append(vector)
    return vectors


if __name__ == '__main__':
    write_vectors(VECTORS_PATH, build_vectors())
