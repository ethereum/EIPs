/// Pay path of the EIP-8141 canonical paymaster. `CanonicalPaymaster.sol` calls it through `DELEGATECALL`,
/// because Solidity cannot emit `TXPARAM`, `HASCLAIM`, or `APPROVE`.
///
/// Calldata is two words: `owner || verifier`. If the transaction proves the claim
/// `0x2020 || leftpad32(owner) || compute_sig_hash(tx)` under `verifier`, i.e. `owner`'s signature over the canonical signature hash,
/// the helper calls `APPROVE(APPROVE_PAYMENT)`, which under `DELEGATECALL` approves the calling paymaster
/// as payer. Otherwise it reverts with `InvalidProof()`, or halts outside a frame transaction.
///
/// The helper refuses direct calls, so a balance it holds can never pay for a transaction.
object "CanonicalPaymasterPay" {
    code {
        let size := datasize("runtime")
        datacopy(0, dataoffset("runtime"), size)
        setimmutable(0, "self", address())
        return(0, size)
    }

    object "runtime" {
        code {
            if eq(address(), loadimmutable("self")) { revert(0, 0) }
            if iszero(eq(calldatasize(), 64)) { revert(0, 0) }

            // TXPARAM(0x08) is the canonical signature hash.
            if iszero(hasClaim(calldataload(32), calldataload(0), txParam(0x08))) { invalidProof() }

            // APPROVE(scope = APPROVE_PAYMENT, length = 0, offset = 0) approves payment and exits.
            verbatim_0i_0o(hex"600160006000aa")

            function txParam(param) -> value {
                value := verbatim_1i_1o(hex"b0", param)
            }

            // HASCLAIM reads the resolved claim: two lengths, padded owner and signing hash.
            function hasClaim(verifier, key, msg) -> found {
                mstore(0, shl(240, 0x2020))
                mstore(2, key)
                mstore(34, msg)
                found := verbatim_3i_1o(hex"b4", verifier, 0, 66)
            }

            function invalidProof() {
                mstore(0, shl(224, 0x09bde339)) // InvalidProof()
                revert(0, 4)
            }
        }
    }
}
