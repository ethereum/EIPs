/// Instructions that `DefaultAccount.sol` needs and Solidity cannot emit, one per call.
/// `APPROVE` and `SETSELFDELEGATE` have to be reached through `DELEGATECALL`, so that `ADDRESS` stays the account.
/// The frame instructions halt outside a frame transaction, and so does the call.
///
/// Calldata is `op (1 byte) || arguments`:
///   1  TXPARAM(param)                  param (32)
///   2  FRAMEPARAM(param, frameIndex)   param (32) || frameIndex (32)
///   3  APPROVE(scope)                  scope (32)
///   4  SETSELFDELEGATE(delegate)       delegate (32)
///   5  VOUCH(key, value)               key (32) || value (32)
/// Operations 1 and 2 return one word. Operations 3 to 5 return nothing.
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
            // The top of the stack is the first input: APPROVE(offset = 0, length = 0, scope = a).
            case 3 { verbatim_3i_0o(hex"aa", 0, 0, a) }
            case 4 { verbatim_1i_0o(hex"a7", a) }
            // The top of the stack is the first input: VOUCH(key = a, value = calldataload(33)).
            case 5 {
                verbatim_2i_0o(hex"a5", a, calldataload(33))
                return(0, 0)
            }
            default { revert(0, 0) }
            return(0, 32)
        }
    }
}
