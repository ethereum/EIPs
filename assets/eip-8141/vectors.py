# The scenarios of `transaction-hash-vectors.json`. Running this file writes the vectors.

import json
from os import path as os_path
from typing import Any, Sequence

from remerkleable.progressive import ProgressiveByteList
from remerkleable.tree import Hasher

from ssz_signing import SSZ_SIGNING_PREFIXES, Domain, SigningData
from ssz_types import (
    FRAME_TX_TYPE, PROOF, PROOF_COMMIT_FLAG, SENDER, VERIFY,
    BasicFrame, BasicFrameTransactionPayload, CommittedProofFrame, Frame, FrameGasAmounts, FrameTxFees,
    ImplicitTargetFrame, ProofClaim, ProofFrame, Transaction, TransactionPayload,
)
from tx_hashes import DOMAIN_FRAME_TX, compute_sig_hash, compute_tx_hash

VECTORS_PATH = os_path.join(os_path.dirname(os_path.realpath(__file__)), 'transaction-hash-vectors.json')

SENDER_ADDRESS = bytes.fromhex('11' * 20)
VERIFIER_ADDRESS = bytes.fromhex('22' * 20)
RECIPIENT_ADDRESS = bytes.fromhex('33' * 20)
BLOB_VERSIONED_HASH = bytes.fromhex('010657f37554c781402a22917dee2f75def7ab966d7b770905398eba3c444014')

Proof = ProgressiveByteList(hash=Hasher.keccak256)


def proof_frame(key: int, msg: int, proof: bytes, committed: bool = False) -> Frame:
    fields = dict(
        mode=PROOF,
        target=VERIFIER_ADDRESS,
        limits=FrameGasAmounts(execution=8_000, state=0),
        claim=ProofClaim(key=key.to_bytes(32, 'big'), msg=msg.to_bytes(32, 'big')),
        proof_length=len(proof),
    )
    if committed:
        return Frame(selector=0x04, data=CommittedProofFrame(
            flags=PROOF_COMMIT_FLAG,
            proof_root=Proof(proof).hash_tree_root(),
            **fields,
        ))
    return Frame(selector=0x03, data=ProofFrame(flags=0, **fields))


def verify_frame(state_gas: int = 0) -> Frame:
    return Frame(selector=0x02, data=ImplicitTargetFrame(
        mode=VERIFY,
        flags=0x3,
        limits=FrameGasAmounts(execution=80_000, state=state_gas),
        value=0,
        data=bytes.fromhex('12345678'),
    ))


def sender_frame() -> Frame:
    return Frame(selector=0x01, data=BasicFrame(
        mode=SENDER,
        flags=0,
        target=RECIPIENT_ADDRESS,
        limits=FrameGasAmounts(execution=30_000, state=0),
        value=0,
        data=bytes.fromhex('0080ff'),
    ))


# Each proof is `(key, msg, proof, committed)`.
EMPTY_PROOF = (1, 0, b'', False)
UNCOMMITTED_PROOF = (1, 0, bytes.fromhex('0001'), False)
COMMITTED_PROOF = (2, 3, bytes.fromhex('0002'), True)

SCENARIOS = {
    'no-proofs': dict(proofs=[]),
    'empty-proof': dict(proofs=[EMPTY_PROOF]),
    'mixed': dict(proofs=[UNCOMMITTED_PROOF, COMMITTED_PROOF], blob_versioned_hashes=[BLOB_VERSIONED_HASH]),
    'replace-uncommitted': dict(
        proofs=[(1, 0, bytes.fromhex('0002'), False), COMMITTED_PROOF],
        blob_versioned_hashes=[BLOB_VERSIONED_HASH],
    ),
    'replace-committed': dict(
        proofs=[UNCOMMITTED_PROOF, (2, 3, bytes.fromhex('0001'), True)],
        blob_versioned_hashes=[BLOB_VERSIONED_HASH],
    ),
}


def frame_transaction(proofs: Sequence[tuple], blob_versioned_hashes: Sequence[bytes] = ()) -> Transaction:
    return Transaction(
        payload=TransactionPayload(selector=0x01, data=BasicFrameTransactionPayload(
            chain_id=1,
            nonce=7,
            sender=SENDER_ADDRESS,
            frames=[proof_frame(*proof) for proof in proofs] + [verify_frame(), sender_frame()],
            fees=FrameTxFees(max_fee=10**18, max_priority_fee_per_gas=10**9),
            blob_versioned_hashes=list(blob_versioned_hashes),
        )),
        proofs=[proof for _, _, proof, _ in proofs],
    )


def to_hex(data: bytes) -> str:
    return '0x' + bytes(data).hex()


def signing_preimage(tx: Any) -> bytes:
    signing_data = SigningData(
        object_root=tx.payload.hash_tree_root(),
        domain=Domain(DOMAIN_FRAME_TX + b'\x00' * 28),
    )
    return SSZ_SIGNING_PREFIXES[Hasher.keccak256] + signing_data.encode_bytes()


def make_vector(name: str, tx: Any) -> dict:
    return {
        'name': name,
        'rawTransaction': to_hex(bytes([FRAME_TX_TYPE]) + tx.encode_bytes()),
        'payloadRoot': to_hex(tx.payload.hash_tree_root()),
        'sigHash': to_hex(compute_sig_hash(tx)),
        'proofRoots': [to_hex(proof.hash_tree_root()) for proof in tx.proofs],
        'proofsRoot': to_hex(tx.proofs.hash_tree_root()),
        'txRoot': to_hex(tx.hash_tree_root()),
        'txHash': to_hex(compute_tx_hash(tx)),
    }


def make_partial(tx: Any) -> dict:
    # The inputs for the transaction hash when the first proof is available only by its root.
    return {
        'signingPreimage': to_hex(signing_preimage(tx)),
        'proofInputs': [
            {'root': to_hex(tx.proofs[0].hash_tree_root())},
            *({'proof': to_hex(proof)} for proof in list(tx.proofs)[1:]),
        ],
    }


def build_vectors() -> list:
    vectors = []
    for name, scenario in SCENARIOS.items():
        tx = frame_transaction(**scenario)
        vector = make_vector(name, tx)
        if name == 'mixed':
            vector['partial'] = make_partial(tx)
        vectors.append(vector)
    return vectors


def write_vectors(vectors_path: str, vectors: list):
    with open(vectors_path, 'w') as f:
        json.dump(vectors, f, indent=2)
        f.write('\n')


if __name__ == '__main__':
    write_vectors(VECTORS_PATH, build_vectors())
