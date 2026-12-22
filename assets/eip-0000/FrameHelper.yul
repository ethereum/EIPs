/// Instructions that `DefaultAccount.sol` needs and Solidity cannot emit, one per call.
/// `APPROVE` and `SETSELFDELEGATE` have to be reached through `DELEGATECALL`, so that `ADDRESS` stays the account.
/// The frame instructions halt outside a frame transaction, and so does the call.
///
/// Calldata is `op (1 byte) || arguments`:
///   1  TXPARAM(param)                  param (32)
///   2  FRAMEPARAM(param, frameIndex)   param (32) || frameIndex (32)
///   3  HASCLAIM(verifier, claim)       verifier (32) || claim
///   4  APPROVE(scope)                  scope (32)
///   5  SETSELFDELEGATE(delegate)       delegate (32)
///   6  VOUCH(key, value)               key (32) || value (32)
/// Operations 1 to 3 return one word. Operations 4 to 6 return nothing.
object "FrameHelper" {
    code {
        datacopy(0, dataoffset("runtime"), datasize("runtime"))
        return(0, datasize("runtime"))
    }

    object "runtime" {
        code {
            let a := calldataload(1)
            switch byte(0, calldataload(0))
            case 1 { mstore(0, verbatim_1i_1o(hex"b0", a)) }
            case 2 { mstore(0, verbatim_2i_1o(hex"b3", calldataload(33), a)) }
            case 3 {
                let length := sub(calldatasize(), 33)
                calldatacopy(0, 33, length)
                mstore(0, verbatim_3i_1o(hex"b4", a, 0, length))
            }
            // The top of the stack is the first input: APPROVE(offset = 0, length = 0, scope = a).
            case 4 { verbatim_3i_0o(hex"aa", 0, 0, a) }
            case 5 { verbatim_1i_0o(hex"a7", a) }
            // The top of the stack is the first input: VOUCH(key = a, value = calldataload(33)).
            case 6 {
                verbatim_2i_0o(hex"a5", a, calldataload(33))
                return(0, 0)
            }
            default { revert(0, 0) }
            return(0, 32)
        }
    }
}
