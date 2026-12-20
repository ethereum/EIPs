import json

# `keyed_nonce` puts the assets of EIP-8141 on the path.
from keyed_nonce import (
    KEYED_NONCE_FIRST_USE_STATE_GAS, MAX_NONCE_KEYS, MAX_NONCE_SEQ, SCENARIOS, VECTORS_PATH,
    build_vectors, current_dir, frame_transaction, validate_nonce_fields,
)
import frame_tx_hashes as plain
from tx_hashes import ssz_transaction
from vectors import to_hex


def test_vectors():
    with open(VECTORS_PATH) as f:
        vectors = json.load(f)
    assert vectors == build_vectors()

    for vector in vectors:
        tx = frame_transaction(**SCENARIOS[vector['name']])
        validate_nonce_fields(tx)
        assert tx.frames[-2].limits.state >= KEYED_NONCE_FIRST_USE_STATE_GAS * len(tx.nonce_keys)

        assert '0x81' + plain.payload_root(tx).hex() + '06000008' + '00' * 36 == vector['signingPreimage']
        assert to_hex(plain.proofs_root(tx)) == vector['proofsRoot']
        assert to_hex(plain.transaction_root(tx)) == vector['txRoot']
        assert to_hex(plain.compute_sig_hash(tx)) == vector['sigHash']
        assert to_hex(plain.compute_sig_hash_40(tx)) == vector['wideSigHash']

    by_name = {vector['name']: vector for vector in vectors}

    assert frame_transaction(**SCENARIOS['legacy-domain-no-proofs']).nonce_keys == []
    with open(current_dir + '/../eip-8141/transaction-hash-vectors.json') as f:
        no_proofs = {vector['name']: vector for vector in json.load(f)}['no-proofs']
    for name, value in no_proofs.items():
        assert name == 'name' or by_name['legacy-domain-no-proofs'][name] == value

    for name in ('different-keys', 'single-use'):
        assert by_name[name]['sigHash'] != by_name['mixed']['sigHash']
        assert by_name[name]['proofsRoot'] == by_name['mixed']['proofsRoot']
    assert frame_transaction(**SCENARIOS['single-use']).nonce == MAX_NONCE_SEQ

    for name in ('replace-sighash-proof', 'replace-explicit-proof'):
        assert by_name[name]['sigHash'] == by_name['mixed']['sigHash']
        assert by_name[name]['txRoot'] != by_name['mixed']['txRoot']
        assert by_name[name]['txHash'] == by_name['mixed']['txHash']
        assert by_name[name]['payloadHash'] != by_name['mixed']['payloadHash']

    mixed = ssz_transaction(frame_transaction(**SCENARIOS['mixed']))
    for name, sighash in (('replace-sighash-proof', True), ('replace-explicit-proof', False)):
        ssz_tx = ssz_transaction(frame_transaction(**SCENARIOS[name]))
        frames = ssz_tx.payload.data().frames
        replaced = [i for i, proof in enumerate(ssz_tx.proofs) if proof != mixed.proofs[i]]
        assert [frames[i].data().data[34:66] == bytes(32) for i in replaced] == [sighash]


def test_nonce_fields():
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
