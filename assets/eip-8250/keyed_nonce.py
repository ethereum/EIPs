# The payload option of this EIP on top of the types of EIP-8141, the rules on its nonce fields,
# and the scenarios of `transaction-hash-vectors.json`. Running this file writes the vectors.

from os import path as os_path
from sys import path
from typing import Any, Sequence

from remerkleable.basic import uint64, uint256
from remerkleable.complex import Container
from remerkleable.progressive import CompatibleUnion, ProgressiveByteList, ProgressiveContainer, ProgressiveList
from remerkleable.tree import Hasher

# Import the types and vector helpers of EIP-8141

current_dir = os_path.dirname(os_path.realpath(__file__))
path.append(current_dir + '/../eip-8141')

from ssz_types import (  # noqa: E402
    BasicFrameTransactionPayload, ExecutionAddress, Frame, FrameTxFees, Root, VersionedHash,
)
from vectors import (  # noqa: E402
    BLOB_VERSIONED_HASH, COMMITTED_PROOF, EMPTY_PROOF, SENDER_ADDRESS, UNCOMMITTED_PROOF,
    make_partial, make_vector, proof_frame, sender_frame, to_hex, verify_frame, write_vectors,
)

VECTORS_PATH = os_path.join(current_dir, 'transaction-hash-vectors.json')

MAX_NONCE_SEQ = 2**64 - 1
MAX_NONCE_KEYS = 16


class KeyedNonceFrameTransactionPayload(
    ProgressiveContainer(active_fields=[1, 0, 1, 1, 1, 1, 1, 1], hash=Hasher.keccak256)
):
    chain_id: uint256
    sender: ExecutionAddress
    frames: ProgressiveList(hash=Hasher.keccak256)[Frame]
    fees: FrameTxFees
    blob_versioned_hashes: ProgressiveList(hash=Hasher.keccak256)[VersionedHash]
    nonce_keys: ProgressiveList(hash=Hasher.keccak256)[uint256]
    nonce_seq: uint64


class TransactionPayload(CompatibleUnion({
    0x01: BasicFrameTransactionPayload,
    0x02: KeyedNonceFrameTransactionPayload,
}, hash=Hasher.keccak256)):
    pass


class Transaction(Container(hash=Hasher.keccak256)):
    payload: TransactionPayload
    proofs: ProgressiveList(hash=Hasher.keccak256)[ProgressiveByteList(hash=Hasher.keccak256)]


def nonce_keys_hash(tx: Transaction) -> Root:
    # A `BasicFrameTransactionPayload` selects the legacy account nonce: its `nonce_keys` are empty.
    payload = tx.payload.data()
    if isinstance(payload, KeyedNonceFrameTransactionPayload):
        return Root(payload.nonce_keys.hash_tree_root())
    return Root(ProgressiveList(hash=Hasher.keccak256)[uint256]().hash_tree_root())


def validate_nonce_fields(tx: Transaction):
    # The rules on `nonce_keys` and `nonce_seq` that their types do not give
    payload = tx.payload.data()
    if isinstance(payload, KeyedNonceFrameTransactionPayload):
        nonce_keys = list(payload.nonce_keys)
        assert nonce_keys != []
        assert len(nonce_keys) <= MAX_NONCE_KEYS
        assert all(a < b for a, b in zip(nonce_keys, nonce_keys[1:]))
    else:
        # A `BasicFrameTransactionPayload` has empty `nonce_keys`, and its `nonce` is the `nonce_seq`.
        assert payload.nonce != MAX_NONCE_SEQ


MIXED = dict(
    proofs=[UNCOMMITTED_PROOF, COMMITTED_PROOF],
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
    'replace-uncommitted': {**MIXED, 'proofs': [(1, 0, bytes.fromhex('0002'), False), COMMITTED_PROOF]},
    'replace-committed': {**MIXED, 'proofs': [UNCOMMITTED_PROOF, (2, 3, bytes.fromhex('0001'), True)]},
}


def frame_transaction(
    proofs: Sequence[tuple],
    blob_versioned_hashes: Sequence[bytes] = (),
    nonce_keys: Any = None,
    nonce_seq: int = 7,
) -> Transaction:
    fields = dict(
        chain_id=1,
        sender=SENDER_ADDRESS,
        fees=FrameTxFees(max_fee=10**18, max_priority_fee_per_gas=10**9),
        blob_versioned_hashes=list(blob_versioned_hashes),
    )
    frames = [proof_frame(*proof) for proof in proofs]
    if nonce_keys is None:
        payload = TransactionPayload(selector=0x01, data=BasicFrameTransactionPayload(
            nonce=nonce_seq,
            frames=frames + [verify_frame(), sender_frame()],
            **fields,
        ))
    else:
        # The first use of a nonce key takes state gas.
        payload = TransactionPayload(selector=0x02, data=KeyedNonceFrameTransactionPayload(
            frames=frames + [verify_frame(state_gas=200_000), sender_frame()],
            nonce_keys=nonce_keys,
            nonce_seq=nonce_seq,
            **fields,
        ))
    return Transaction(payload=payload, proofs=[proof for _, _, proof, _ in proofs])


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
