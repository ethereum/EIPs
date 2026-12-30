# pip install "eth-remerkleable @ git+https://github.com/etan-status/remerkleable@v0.1.34"
from typing import Any

from remerkleable.basic import uint8, uint64, uint128, uint256
from remerkleable.byte_arrays import ByteVector, Bytes4, Bytes32, Bytes40, hash_tree_root
from remerkleable.complex import Container, List
from remerkleable.progressive import CompatibleUnion, ProgressiveByteList, ProgressiveContainer, ProgressiveList
from remerkleable.tree import Hasher

from frame_tx_hashes import DOMAIN_FRAME_TX, PROOF, SHAKE256_320_SSZ_SIGNING_PREFIX, FrameTx, claim_length

MAX_TOPICS_PER_LOG = 4

SSZObject = Any
DomainType = Bytes4(hash=Hasher.sha256)
Root = Bytes40(hash=Hasher.shake256_320)
Hash40 = Bytes40(hash=Hasher.shake256_320)
Domain = Bytes40(hash=Hasher.shake256_320)
ExecutionAddress = ByteVector(hash=Hasher.shake256_320)[20]
VersionedHash = Bytes32(hash=Hasher.shake256_320)


class FrameGasAmounts(ProgressiveContainer(active_fields=[1] * 2, hash=Hasher.shake256_320)):
    execution: uint64
    state: uint64


class BasicFrame(ProgressiveContainer(active_fields=[1] * 6, hash=Hasher.shake256_320)):
    mode: uint8
    flags: uint8
    target: ExecutionAddress
    limits: FrameGasAmounts
    value: uint256
    data: ProgressiveByteList(hash=Hasher.shake256_320)


class Frame(CompatibleUnion({
    0x01: BasicFrame,
}, hash=Hasher.shake256_320)):
    pass


class FrameTxFees(ProgressiveContainer(active_fields=[1] * 2, hash=Hasher.shake256_320)):
    max_fee: uint128
    max_priority_fee_per_gas: uint128


class BasicFrameTransactionPayload(ProgressiveContainer(active_fields=[1] * 7, hash=Hasher.shake256_320)):
    chain_id: uint256
    nonce_keys: ProgressiveList(hash=Hasher.shake256_320)[uint256]
    nonce: uint64
    sender: ExecutionAddress
    frames: ProgressiveList(hash=Hasher.shake256_320)[Frame]
    fees: FrameTxFees
    blob_versioned_hashes: ProgressiveList(hash=Hasher.shake256_320)[VersionedHash]


class FrameTransactionPayload(CompatibleUnion({
    0x01: BasicFrameTransactionPayload,
}, hash=Hasher.shake256_320)):
    pass


class Transaction(Container(hash=Hasher.shake256_320)):
    payload: FrameTransactionPayload
    proofs: ProgressiveList(hash=Hasher.shake256_320)[ProgressiveByteList(hash=Hasher.shake256_320)]


class Log(Container(hash=Hasher.shake256_320)):
    address: ExecutionAddress
    topics: List(hash=Hasher.shake256_320)[Bytes32(hash=Hasher.shake256_320), MAX_TOPICS_PER_LOG]
    data: ProgressiveByteList(hash=Hasher.shake256_320)


class BasicFrameReceipt(ProgressiveContainer(active_fields=[1] * 3, hash=Hasher.shake256_320)):
    status: uint8
    gas_used: FrameGasAmounts
    logs: ProgressiveList(hash=Hasher.shake256_320)[Log]


class FrameReceipt(CompatibleUnion({
    0x01: BasicFrameReceipt,
}, hash=Hasher.shake256_320)):
    pass


class FrameTransactionReceipt(ProgressiveContainer(active_fields=[1] * 3, hash=Hasher.shake256_320)):
    cumulative_gas_used: uint64
    payer: ExecutionAddress
    frame_receipts: ProgressiveList(hash=Hasher.shake256_320)[FrameReceipt]


class Receipt(CompatibleUnion({
    0x01: FrameTransactionReceipt,
}, hash=Hasher.shake256_320)):
    pass


class SigningData(Container(hash=Hasher.shake256_320)):
    object_root: Root
    domain: Domain


def compute_signing_hash(ssz_object: SSZObject, domain: Domain) -> Hash40:
    signing_data = SigningData(
        object_root=hash_tree_root(ssz_object, hash=Hasher.shake256_320),
        domain=domain,
    )
    return Hash40(Hasher.shake256_320(SHAKE256_320_SSZ_SIGNING_PREFIX + signing_data.encode_bytes()))


def compute_ssz_sig_hash(ssz_object: SSZObject, domain_type: DomainType) -> Hash40:
    return compute_signing_hash(ssz_object, Domain(domain_type + b'\x00' * 36))


def ssz_frame(frame, data) -> Frame:
    return Frame(selector=0x01, data=BasicFrame(
        mode=frame.mode,
        flags=frame.flags,
        target=frame.target,
        limits=FrameGasAmounts(execution=frame.limits.execution, state=frame.limits.state),
        value=frame.value,
        data=data,
    ))


def ssz_transaction(tx: FrameTx) -> Transaction:
    frames, proofs = [], []
    for frame in tx.frames:
        data = frame.data
        if frame.mode == PROOF:
            end = claim_length(frame.data)
            proof = frame.data[end:]
            data = frame.data[:end] + len(proof).to_bytes(4, "big")
            proofs.append(proof)
        frames.append(ssz_frame(frame, data))
    return Transaction(
        payload=FrameTransactionPayload(selector=0x01, data=BasicFrameTransactionPayload(
            chain_id=tx.chain_id,
            nonce_keys=tx.nonce_keys,
            nonce=tx.nonce,
            sender=tx.sender,
            frames=frames,
            fees=FrameTxFees(
                max_fee=tx.fees.max_fee,
                max_priority_fee_per_gas=tx.fees.max_priority_fee_per_gas,
            ),
            blob_versioned_hashes=tx.blob_versioned_hashes,
        )),
        proofs=proofs,
    )


def ssz_receipt(cumulative_gas_used, payer, frame_receipts) -> Receipt:
    return Receipt(selector=0x01, data=FrameTransactionReceipt(
        cumulative_gas_used=cumulative_gas_used,
        payer=payer,
        frame_receipts=[
            FrameReceipt(selector=0x01, data=BasicFrameReceipt(
                status=frame_receipt.status,
                gas_used=FrameGasAmounts(
                    execution=frame_receipt.gas_used.execution,
                    state=frame_receipt.gas_used.state,
                ),
                logs=[Log(address=log.address, topics=log.topics, data=log.data) for log in frame_receipt.logs],
            ))
            for frame_receipt in frame_receipts
        ],
    ))


def compute_sig_hash_40(tx: FrameTx) -> Hash40:
    return compute_ssz_sig_hash(ssz_transaction(tx).payload, DOMAIN_FRAME_TX)
