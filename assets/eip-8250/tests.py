# Needs the library that `../eip-8141/README.md` names.

import json

# `keyed_nonce` puts the assets of EIP-8141 on the path.
from keyed_nonce import (
    KEYED_NONCE_FIRST_USE_STATE_GAS, MAX_NONCE_KEYS, MAX_NONCE_SEQ, SCENARIOS, VECTORS_PATH,
    build_vectors, current_dir, frame_transaction, nonce_keys_hash, validate_nonce_fields,
)
from ssz_types import FRAME_TX_TYPE, Transaction
from tx_hashes import compute_sig_hash, compute_tx_hash, validate_ssz_form
from vectors import to_hex


def test_vectors():
    with open(VECTORS_PATH) as f:
        vectors = json.load(f)
    assert vectors == build_vectors()

    for vector in vectors:
        raw_transaction = bytes.fromhex(vector['rawTransaction'][2:])
        assert raw_transaction[0] == FRAME_TX_TYPE
        tx = Transaction.decode_bytes(raw_transaction[1:])
        validate_ssz_form(tx, raw_transaction[1:])
        validate_nonce_fields(tx)
        assert tx == frame_transaction(**SCENARIOS[vector['name']])
        # The VERIFY frame holds the state gas of a first use of each nonce key.
        payload = tx.payload.data()
        assert list(payload.frames)[-2].data().limits.state >= KEYED_NONCE_FIRST_USE_STATE_GAS * len(payload.nonce_keys)

        for name, value in (
            ('payloadRoot', tx.payload),
            ('proofsRoot', tx.proofs),
            ('txRoot', tx),
        ):
            assert to_hex(value.hash_tree_root()) == vector[name]
        assert [to_hex(proof.hash_tree_root()) for proof in tx.proofs] == vector['proofRoots']

        assert to_hex(compute_sig_hash(tx)) == vector['sigHash']
        assert to_hex(compute_tx_hash(tx)) == vector['txHash']
        assert to_hex(nonce_keys_hash(tx)) == vector['nonceKeysHash']

    by_name = {vector['name']: vector for vector in vectors}

    # A transaction that uses the legacy account nonce keeps its EIP-8141 payload and hashes.
    assert frame_transaction(**SCENARIOS['legacy-domain-no-proofs']).payload.data().nonce_keys == []
    with open(current_dir + '/../eip-8141/transaction-hash-vectors.json') as f:
        no_proofs = {vector['name']: vector for vector in json.load(f)}['no-proofs']
    for name, value in no_proofs.items():
        assert name == 'name' or by_name['legacy-domain-no-proofs'][name] == value

    # The key list and the sequence are signed.
    for name in ('different-keys', 'single-use'):
        assert by_name[name]['sigHash'] != by_name['mixed']['sigHash']
        assert by_name[name]['proofsRoot'] == by_name['mixed']['proofsRoot']
    assert by_name['different-keys']['nonceKeysHash'] != by_name['mixed']['nonceKeysHash']
    assert by_name['single-use']['nonceKeysHash'] == by_name['mixed']['nonceKeysHash']
    assert frame_transaction(**SCENARIOS['single-use']).payload.data().nonce == MAX_NONCE_SEQ

    # Replacing a proof keeps both nonce fields.
    for name in ('replace-sighash-proof', 'replace-explicit-proof'):
        assert by_name[name]['sigHash'] == by_name['mixed']['sigHash']
        assert by_name[name]['txHash'] != by_name['mixed']['txHash']
        assert by_name[name]['nonceKeysHash'] == by_name['mixed']['nonceKeysHash']

    # Each replacement replaces the proof of the claim that its name says; a zero `msg` stands for the signature hash.
    mixed = frame_transaction(**SCENARIOS['mixed'])
    for name, sighash in (('replace-sighash-proof', True), ('replace-explicit-proof', False)):
        tx = frame_transaction(**SCENARIOS[name])
        frames = tx.payload.data().frames
        replaced = [i for i, proof in enumerate(tx.proofs) if proof != mixed.proofs[i]]
        assert [frames[i].data().claim.msg == bytes(32) for i in replaced] == [sighash]


def test_nonce_fields():
    # An account nonce of `MAX_NONCE_SEQ`, and a key list that is too long or not strictly increasing
    refused = [dict(nonce_seq=MAX_NONCE_SEQ)] + [
        dict(nonce_keys=nonce_keys, nonce_seq=0)
        for nonce_keys in (list(range(1, MAX_NONCE_KEYS + 2)), [2, 1], [1, 1])
    ]
    for scenario in refused:
        try:
            validate_nonce_fields(frame_transaction(proofs=[], **scenario))
        except AssertionError:
            continue
        raise AssertionError(scenario)
    validate_nonce_fields(frame_transaction(proofs=[], nonce_seq=MAX_NONCE_SEQ - 1))
    validate_nonce_fields(frame_transaction(proofs=[], nonce_keys=list(range(MAX_NONCE_KEYS)), nonce_seq=0))


if __name__ == '__main__':
    test_vectors()
    test_nonce_fields()
