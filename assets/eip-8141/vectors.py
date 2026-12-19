import json
from os import path as os_path
from typing import Any, Sequence

from ssz_signing import SHAKE256_320_SSZ_SIGNING_PREFIX, Domain, SigningData
from ssz_types import (
    FRAME_TX_TYPE, PROOF, SENDER, VERIFY,
    BasicFrame, BasicFrameTransactionPayload, ExecutionAddress, Frame, FrameGasAmounts, FrameTxFees,
    Transaction, TransactionPayload,
)
from tx_hashes import DOMAIN_FRAME_TX, compute_sig_hash, compute_sig_hash_40, compute_tx_hash

VECTORS_PATH = os_path.join(os_path.dirname(os_path.realpath(__file__)), 'transaction-hash-vectors.json')

SENDER_ADDRESS = bytes.fromhex('11' * 20)
VERIFIER_ADDRESS = bytes.fromhex('22' * 20)
RECIPIENT_ADDRESS = bytes.fromhex('33' * 20)
BLOB_VERSIONED_HASH = bytes.fromhex('010657f37554c781402a22917dee2f75def7ab966d7b770905398eba3c444014')


def proof_frame(key: bytes, msg: bytes, proof: bytes) -> Frame:
    return Frame(selector=0x01, data=BasicFrame(
        mode=PROOF,
        flags=0,
        target=VERIFIER_ADDRESS,
        limits=FrameGasAmounts(execution=8_000, state=0),
        value=0,
        data=bytes([len(key), len(msg)]) + key + msg + len(proof).to_bytes(4, 'big'),
    ))


def verify_frame(state_gas: int = 0) -> Frame:
    return Frame(selector=0x01, data=BasicFrame(
        mode=VERIFY,
        flags=0x3,
        target=ExecutionAddress(),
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


def word(value: int) -> bytes:
    return value.to_bytes(32, 'big')


# Each proof is `(key, msg, proof)`.
EMPTY_PROOF = (word(1), bytes(32), b'')
SIGHASH_PROOF = (word(1), bytes(32), bytes.fromhex('0001'))
EXPLICIT_PROOF = (word(2), word(3), bytes.fromhex('0002'))

KEY_32 = bytes(range(0x01, 0x21))

MIXED = dict(proofs=[SIGHASH_PROOF, EXPLICIT_PROOF], blob_versioned_hashes=[BLOB_VERSIONED_HASH])

SCENARIOS = {
    'no-proofs': dict(proofs=[]),
    'empty-proof': dict(proofs=[EMPTY_PROOF]),
    'mixed': MIXED,
    'replace-sighash-proof': {**MIXED, 'proofs': [(word(1), bytes(32), bytes.fromhex('0002')), EXPLICIT_PROOF]},
    'replace-explicit-proof': {**MIXED, 'proofs': [SIGHASH_PROOF, (word(2), word(3), bytes.fromhex('0001'))]},
    'variable-sighash': dict(proofs=[(bytes(32) + b'\x01' * 8, bytes(32), b'')]),
    'variable-32-40': dict(proofs=[(KEY_32, bytes(range(0x21, 0x49)), bytes.fromhex('00fe'))]),
    'variable-40-32': dict(proofs=[(bytes(range(0x01, 0x29)), bytes(range(0x29, 0x49)), bytes.fromhex('00fe'))]),
    'wide-40': dict(proofs=[(KEY_32, bytes(40), b'')]),
    'literal-40': dict(proofs=[(KEY_32, bytes(39) + b'\x01', b'')]),
    'literal-41': dict(proofs=[(KEY_32, bytes(41), b'')]),
}


def frame_transaction(proofs: Sequence[tuple], blob_versioned_hashes: Sequence[bytes] = ()) -> Transaction:
    return Transaction(
        payload=TransactionPayload(selector=0x01, data=BasicFrameTransactionPayload(
            chain_id=1,
            nonce_keys=[],
            nonce=7,
            sender=SENDER_ADDRESS,
            frames=[proof_frame(*proof) for proof in proofs] + [verify_frame(), sender_frame()],
            fees=FrameTxFees(max_fee=10**18, max_priority_fee_per_gas=10**9),
            blob_versioned_hashes=list(blob_versioned_hashes),
        )),
        proofs=[proof for _, _, proof in proofs],
    )


def to_hex(data: bytes) -> str:
    return '0x' + bytes(data).hex()


def make_vector(name: str, tx: Any) -> dict:
    return {
        'name': name,
        'rawTransaction': to_hex(bytes([FRAME_TX_TYPE]) + tx.encode_bytes()),
        'payloadRoot': to_hex(tx.payload.hash_tree_root()),
        'sigHash': to_hex(compute_sig_hash(tx)),
        'wideSigHash': to_hex(compute_sig_hash_40(tx)),
        'proofRoots': [to_hex(proof.hash_tree_root()) for proof in tx.proofs],
        'proofsRoot': to_hex(tx.proofs.hash_tree_root()),
        'txRoot': to_hex(tx.hash_tree_root()),
        'txHash': to_hex(compute_tx_hash(tx)),
    }


def make_partial(tx: Any) -> dict:
    signing_data = SigningData(object_root=tx.payload.hash_tree_root(), domain=Domain(DOMAIN_FRAME_TX + b'\x00' * 36))
    return {
        'signingPreimage': to_hex(SHAKE256_320_SSZ_SIGNING_PREFIX + signing_data.encode_bytes()),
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
