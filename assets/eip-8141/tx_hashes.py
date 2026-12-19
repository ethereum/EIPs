from remerkleable.tree import Hasher

from frame_tx_hashes import FrameTx, claim_length
from ssz_signing import DomainType, Hash40, compute_ssz_sig_hash
from ssz_types import (
    FRAME_TX_TYPE, PROOF,
    BasicFrame, BasicFrameReceipt, BasicFrameTransactionPayload, Frame, FrameGasAmounts,
    FrameReceipt, FrameTransactionPayload, FrameTransactionReceipt, FrameTxFees, Log, Receipt, Transaction,
)

DOMAIN_FRAME_TX = DomainType('0x06000008')

keccak = Hasher.keccak256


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


def compute_sig_hash(tx: FrameTx) -> bytes:
    return compute_sig_hash_40(tx)[:32]


def compute_tx_hash(tx: FrameTx) -> bytes:
    return keccak(bytes([FRAME_TX_TYPE]) + ssz_transaction(tx).payload.hash_tree_root())


def transaction_trie_value(tx: FrameTx) -> bytes:
    return bytes([FRAME_TX_TYPE]) + ssz_transaction(tx).hash_tree_root()


def receipt_trie_value(cumulative_gas_used, payer, frame_receipts) -> bytes:
    return bytes([FRAME_TX_TYPE]) + ssz_receipt(cumulative_gas_used, payer, frame_receipts).hash_tree_root()
