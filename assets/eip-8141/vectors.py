import json
from os import path as os_path
from typing import Any, Sequence

import frame_tx_hashes as plain
from ssz_signing import SHAKE256_320_SSZ_SIGNING_PREFIX, Domain, SigningData
from ssz_types import FRAME_TX_TYPE, PROOF, SENDER, VERIFY
from tx_hashes import DOMAIN_FRAME_TX, compute_sig_hash, compute_sig_hash_40, compute_tx_hash, ssz_transaction

VECTORS_PATH = os_path.join(os_path.dirname(os_path.realpath(__file__)), 'transaction-hash-vectors.json')

SENDER_ADDRESS = bytes.fromhex('11' * 20)
VERIFIER_ADDRESS = bytes.fromhex('22' * 20)
RECIPIENT_ADDRESS = bytes.fromhex('33' * 20)
BLOB_VERSIONED_HASH = bytes.fromhex('010657f37554c781402a22917dee2f75def7ab966d7b770905398eba3c444014')


def proof_frame(key: bytes, msg: bytes, proof: bytes) -> plain.Frame:
    return plain.Frame(
        mode=PROOF,
        flags=0,
        target=VERIFIER_ADDRESS,
        limits=plain.FrameLimits(execution=8_000, state=0),
        value=0,
        data=bytes([len(key), len(msg)]) + key + msg + proof,
    )


def verify_frame(state_gas: int = 0) -> plain.Frame:
    return plain.Frame(
        mode=VERIFY,
        flags=0x3,
        target=SENDER_ADDRESS,
        limits=plain.FrameLimits(execution=80_000, state=state_gas),
        value=0,
        data=bytes.fromhex('12345678'),
    )


def sender_frame() -> plain.Frame:
    return plain.Frame(
        mode=SENDER,
        flags=0,
        target=RECIPIENT_ADDRESS,
        limits=plain.FrameLimits(execution=30_000, state=0),
        value=0,
        data=bytes.fromhex('0080ff'),
    )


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


RESOLVED_CLAIMS = ('wide-40', 'literal-40', 'literal-41')


def frame_transaction(proofs: Sequence[tuple], blob_versioned_hashes: Sequence[bytes] = ()) -> plain.FrameTx:
    return plain.FrameTx(
        chain_id=1,
        nonce_keys=[],
        nonce=7,
        sender=SENDER_ADDRESS,
        frames=[proof_frame(*proof) for proof in proofs] + [verify_frame(), sender_frame()],
        fees=plain.FrameTxFees(max_fee=10**18, max_priority_fee_per_gas=10**9),
        blob_versioned_hashes=list(blob_versioned_hashes),
    )


def rlp(item: Any) -> bytes:
    if isinstance(item, int):
        item = item.to_bytes((item.bit_length() + 7) // 8, 'big')
    if isinstance(item, bytes):
        if len(item) == 1 and item[0] < 0x80:
            return item
        offset, body = 0x80, item
    else:
        offset, body = 0xc0, b''.join(rlp(element) for element in item)
    if len(body) < 56:
        return bytes([offset + len(body)]) + body
    length = len(body).to_bytes((len(body).bit_length() + 7) // 8, 'big')
    return bytes([offset + 55 + len(length)]) + length + body


def raw_transaction(tx: plain.FrameTx) -> bytes:
    return bytes([FRAME_TX_TYPE]) + rlp([
        tx.chain_id,
        tx.nonce_keys,
        tx.nonce,
        tx.sender,
        [
            [frame.mode, frame.flags, frame.target, [frame.limits.execution, frame.limits.state],
             frame.value, frame.data]
            for frame in tx.frames
        ],
        [tx.fees.max_fee, tx.fees.max_priority_fee_per_gas],
        tx.blob_versioned_hashes,
    ])


def to_hex(data: bytes) -> str:
    return '0x' + bytes(data).hex()


def make_vector(name: str, tx: plain.FrameTx) -> dict:
    ssz_tx = ssz_transaction(tx)
    return {
        'name': name,
        'rawTransaction': to_hex(raw_transaction(tx)),
        'payloadRoot': to_hex(ssz_tx.payload.hash_tree_root()),
        'sigHash': to_hex(compute_sig_hash(tx)),
        'wideSigHash': to_hex(compute_sig_hash_40(tx)),
        'proofRoots': [to_hex(proof.hash_tree_root()) for proof in ssz_tx.proofs],
        'proofsRoot': to_hex(ssz_tx.proofs.hash_tree_root()),
        'txRoot': to_hex(ssz_tx.hash_tree_root()),
        'txHash': to_hex(compute_tx_hash(tx)),
    }


def resolve_claim(data: bytes, sig_hash_40: bytes) -> bytes:
    end = plain.claim_length(data)
    start = 2 + data[0]
    m = data[1]
    if m in (32, 40) and data[start:end] == bytes(m):
        return data[:start] + sig_hash_40[:m]
    return data[:end]


def make_partial(tx: plain.FrameTx) -> dict:
    ssz_tx = ssz_transaction(tx)
    signing_data = SigningData(
        object_root=ssz_tx.payload.hash_tree_root(),
        domain=Domain(DOMAIN_FRAME_TX + b'\x00' * 36),
    )
    return {
        'signingPreimage': to_hex(SHAKE256_320_SSZ_SIGNING_PREFIX + signing_data.encode_bytes()),
        'proofInputs': [
            {'root': to_hex(ssz_tx.proofs[0].hash_tree_root())},
            *({'proof': to_hex(proof)} for proof in list(ssz_tx.proofs)[1:]),
        ],
    }


def build_vectors() -> list:
    vectors = []
    for name, scenario in SCENARIOS.items():
        tx = frame_transaction(**scenario)
        vector = make_vector(name, tx)
        if name == 'mixed':
            vector['partial'] = make_partial(tx)
        if name in RESOLVED_CLAIMS:
            sig_hash_40 = compute_sig_hash_40(tx)
            vector['resolvedClaims'] = [
                to_hex(resolve_claim(frame.data, sig_hash_40)) for frame in tx.frames if frame.mode == PROOF
            ]
        vectors.append(vector)
    return vectors


def write_vectors(vectors_path: str, vectors: list):
    with open(vectors_path, 'w') as f:
        json.dump(vectors, f, indent=2)
        f.write('\n')


if __name__ == '__main__':
    write_vectors(VECTORS_PATH, build_vectors())
