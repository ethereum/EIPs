/// Source of `DEFAULT_PQ_ACCOUNT_CODE`, the code of the default account contract.
///
/// Clients run this code for `DEFAULT_PQ_ACCOUNT_DELEGATE`. It is never deployed, so the object has no constructor:
/// its code is the runtime code. `address()` is the account. `KEYSTORE` is a linker symbol, which is replaced with the
/// address of the keystore.
///
/// It is written in Yul because Solidity cannot emit the frame instructions, `SETSELFDELEGATE` and `VOUCH`.
/// Every failed check reverts with empty return data.
object "DefaultAccount" {
    code {
        // ---- Dispatch ----

        // Only a frame has `ENTRY_POINT` as its caller, so the frame instructions are available.
        if eq(caller(), 0xaa) {
            let frame := txParam(0x0a) // the index of the current frame
            // The data of a `VERIFY` frame is the selector of `verify()` and `auth`. Any other data reverts.
            if eq(frameParam(frame, 0x02), 1) {
                require(eq(shr(224, calldataload(0)), 0xfc735e99))
                require(signedTransaction(4, sub(calldatasize(), 4)))
                approve(frameParam(frame, 0x06)) // the allowed scope
            }
        }

        if iszero(calldatasize()) { stop() }
        require(gt(calldatasize(), 3))

        let selector := shr(224, calldataload(0))
        switch selector
        case 0xca5eb5e1 { setDelegate() }
        case 0x82fbdc9c { register() }
        case 0x772f7882 { vouch() }
        case 0x01ffc9a7 { supportsInterface() }
        // onERC721Received, onERC1155Received and onERC1155BatchReceived return their own selector.
        case 0x150b7a02 { returnSelector(selector) }
        case 0xf23a6e61 { returnSelector(selector) }
        case 0xbc197c81 { returnSelector(selector) }
        case 0x1626ba7e { isValidSignature() }
        default { revert(0, 0) }

        // ---- Functions of the account. None of them returns to the dispatch. ----

        /// setDelegate(address delegate), as in EIP-8571
        function setDelegate() {
            require(eq(caller(), address()))
            require(gt(calldatasize(), 35))
            let delegate := calldataload(4)
            require(delegate)
            require(iszero(shr(160, delegate)))

            // This turns off an ECDSA key that is still on, so the account must hold a full key in the keystore.
            mstore(0, shl(224, 0x46f6dce2)) // signerCount(address)
            mstore(4, address())
            require(staticcall(gas(), keystore(), 0, 36, 0, 64))
            require(eq(returndatasize(), 64))
            require(mload(32)) // the number of full keys

            setSelfDelegate(delegate)
        }

        /// register(bytes auth)
        /// Adds the key that `auth` names, which must have signed the transaction. Other rows stay.
        function register() {
            require(eq(caller(), address()))
            require(gt(calldatasize(), 67))
            require(eq(calldataload(4), 0x20))
            let length := calldataload(36)
            require(gt(length, 19))
            require(iszero(gt(length, sub(calldatasize(), 68))))

            // The account may have written the row before it moved to this code.
            if signedTransaction(68, length) { stop() }

            let authenticator := shr(96, calldataload(68))
            let dataLength := sub(length, 20)
            mstore(0, shl(224, 0x36121e23)) // authenticateTransaction(bytes) of the authenticator
            mstore(4, 0x20)
            mstore(36, dataLength)
            let size := copyPadded(68, 88, dataLength)
            require(staticcall(gas(), authenticator, 0, size, 0, 32))
            require(eq(returndatasize(), 32))
            let id := mload(0)

            // The keystore reverts for a zero id, which means that no key signed.
            mstore(0, shl(224, 0x994a1d77)) // addSigner(bytes32,bytes12,address)
            mstore(4, id)
            mstore(36, 0)
            mstore(68, authenticator)
            require(call(gas(), keystore(), 0, 0, 100, 0, 0))

            require(signedTransaction(68, length))
            stop()
        }

        /// vouch(bytes32 key, bytes32 value, bytes auth)
        /// The account's own `SENDER` frame needs a key that signed the transaction. Any other caller, such as a
        /// relayer, needs a key that signed this vouch.
        function vouch() {
            require(gt(calldatasize(), 131))
            let key := calldataload(4)
            let value := calldataload(36)
            require(eq(calldataload(68), 0x60))
            let length := calldataload(100)
            require(iszero(gt(length, sub(calldatasize(), 132))))

            switch eq(caller(), address())
            case 1 { require(signedTransaction(132, length)) }
            default {
                // keccak256("Vouch(bytes32 key,bytes32 value)")
                mstore(0, 0xf73fb97f09c68f85fb990a2eeb2ae112a222457ef2625c39d370b4da8f6c7333)
                mstore(32, key)
                mstore(64, value)
                require(signedMessage(typedDataHash(keccak256(0, 96)), 132, length))
            }

            setVouch(key, value)
            stop()
        }

        /// supportsInterface(bytes4 interfaceId)
        function supportsInterface() {
            require(gt(calldatasize(), 35))
            let id := shr(224, calldataload(4))
            // ERC-165, the ERC-721 receiver and the ERC-1155 receiver
            mstore(0, or(or(eq(id, 0x01ffc9a7), eq(id, 0x150b7a02)), eq(id, 0x4e2312e0)))
            return(0, 32)
        }

        /// isValidSignature(bytes32 hash, bytes signature)
        function isValidSignature() {
            require(gt(calldatasize(), 99))
            require(eq(calldataload(36), 0x40))
            let length := calldataload(68)
            require(iszero(gt(length, sub(calldatasize(), 100))))

            // keccak256("AccountMessage(bytes32 hash)")
            mstore(0, 0x53fcaa16e47bfe821d908f02fb6f87b231d1b28e4a1be513d8bff33e80d11d46)
            mstore(32, calldataload(4))
            if signedMessage(typedDataHash(keccak256(0, 64)), 100, length) { returnSelector(0x1626ba7e) }
            returnSelector(0xffffffff)
        }

        // ---- Keys. `auth` is the `length` bytes of calldata at `offset`. ----

        /// 1 if a full key of the account signed the current transaction, 0 otherwise
        function signedTransaction(offset, length) -> signed {
            mstore(0, shl(224, 0xf3971b05)) // authenticateTransaction(address,bytes)
            mstore(4, address())
            mstore(36, 0x40)
            mstore(68, length)
            signed := isFullKey(copyPadded(100, offset, length))
        }

        /// 1 if a full key of the account signed `hash`, 0 otherwise
        function signedMessage(hash, offset, length) -> signed {
            mstore(0, shl(224, 0x1b78af85)) // authenticate(address,bytes32,bytes)
            mstore(4, address())
            mstore(36, hash)
            mstore(68, 0x60)
            mstore(100, length)
            signed := isFullKey(copyPadded(132, offset, length))
        }

        /// Asks the keystore which key signed, with the first `size` bytes of memory as the calldata.
        /// A nonzero `id` with a zero `config` is a full key.
        function isFullKey(size) -> full {
            let ok := staticcall(gas(), keystore(), 0, size, 0, 64)
            if and(ok, eq(returndatasize(), 64)) {
                full := and(iszero(iszero(mload(0))), iszero(mload(32)))
            }
        }

        /// The EIP-712 digest of a struct hash, in the domain of this account
        function typedDataHash(structHash) -> hash {
            // keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)")
            mstore(0, 0x8b73c3c69bb8fe3d512ecc4cf759cc79239f7b179b0ffacaa9a75d522b39400f)
            // keccak256("EIP-8573 Account")
            mstore(32, 0x86997b2bab9cb0a94e134b7971a778b75e54cd53a29af1bb4a10c7babe5716b6)
            // keccak256("1")
            mstore(64, 0xc89efdaa54c0f20c7adf612882df0950f5a951637e0307cdcb4c672f298b8bc6)
            mstore(96, chainid())
            mstore(128, address())
            let domain := keccak256(0, 160)

            mstore(0, shl(240, 0x1901))
            mstore(2, domain)
            mstore(34, structHash)
            hash := keccak256(0, 66)
        }

        function keystore() -> a { a := linkersymbol("KEYSTORE") }

        // ---- Utilities ----

        function require(condition) {
            if iszero(condition) { revert(0, 0) }
        }

        /// Copies `length` bytes of calldata to the end of an ABI encoding, pads them with zeros to whole words and
        /// returns the size of the encoding.
        function copyPadded(to, offset, length) -> size {
            calldatacopy(to, offset, length)
            mstore(add(to, length), 0)
            size := add(to, and(add(length, 31), not(31)))
        }

        function returnSelector(s) {
            mstore(0, shl(224, s))
            return(0, 32)
        }

        // ---- Instructions that Yul has no name for. The first argument is the top of the stack. ----

        function txParam(param) -> value { value := verbatim_1i_1o(hex"b0", param) }
        function frameParam(frame, param) -> value { value := verbatim_2i_1o(hex"b3", frame, param) }
        function setVouch(key, value) { verbatim_2i_0o(hex"a5", key, value) }

        // `APPROVE` and `SETSELFDELEGATE` end the call.
        function approve(scope) {
            verbatim_3i_0o(hex"aa", 0, 0, scope)
            invalid()
        }
        function setSelfDelegate(delegate) {
            verbatim_1i_0o(hex"a7", delegate)
            invalid()
        }
    }
}
