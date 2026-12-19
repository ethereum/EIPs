from remerkleable.basic import uint8, uint64, uint256
from remerkleable.byte_arrays import ByteVector, Bytes32
from remerkleable.complex import Container, List
from remerkleable.progressive import CompatibleUnion, ProgressiveByteList, ProgressiveContainer, ProgressiveList
from remerkleable.tree import Hasher

FRAME_TX_TYPE = 0x06
MAX_TOPICS_PER_LOG = 4

DEFAULT = 0
VERIFY = 1
SENDER = 2
PROOF = 3

ExecutionAddress = ByteVector(hash=Hasher.shake256_320)[20]
Hash32 = Bytes32(hash=Hasher.shake256_320)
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
    max_fee: uint256
    max_priority_fee_per_gas: uint256


class BasicFrameTransactionPayload(ProgressiveContainer(active_fields=[1] * 7, hash=Hasher.shake256_320)):
    chain_id: uint256
    nonce_keys: ProgressiveList(hash=Hasher.shake256_320)[uint256]
    nonce: uint64
    sender: ExecutionAddress
    frames: ProgressiveList(hash=Hasher.shake256_320)[Frame]
    fees: FrameTxFees
    blob_versioned_hashes: ProgressiveList(hash=Hasher.shake256_320)[VersionedHash]


class TransactionPayload(CompatibleUnion({
    0x01: BasicFrameTransactionPayload,
}, hash=Hasher.shake256_320)):
    pass


class Transaction(Container(hash=Hasher.shake256_320)):
    payload: TransactionPayload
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
