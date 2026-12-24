// SPDX-License-Identifier: CC0-1.0
pragma solidity 0.8.30;

interface IKeystore {
    function authenticate(address account, bytes32 hash, bytes calldata auth)
        external
        view
        returns (bytes32 id, bytes12 config);
    function authenticateTransaction(address account, bytes calldata auth)
        external
        view
        returns (bytes32 id, bytes12 config);
    function signerCount(address account) external view returns (uint256 all, uint256 full);
    function addSigner(bytes32 id, bytes12 config, address authenticator) external;
}

interface IAuthenticator {
    function authenticateTransaction(bytes calldata data) external view returns (bytes32 id);
}

/// @notice Reference implementation of the default account contract. Accounts run it through the delegation
///         `0xef0101 || address(DefaultAccount)`, so `address(this)` is the account.
/// @dev Solidity cannot emit the frame instructions or `SETSELFDELEGATE`, so they run in `FrameHelper.yul`.
///      All calls enter through `fallback`: the data of a `VERIFY` frame has no selector, and it could
///      otherwise collide with one. Every failure reverts with empty return data.
contract DefaultAccount {
    address private constant ENTRY_POINT = address(0xaa);
    uint256 private constant MODE_VERIFY = 1;

    // Parameters of `TXPARAM` and `FRAMEPARAM`.
    uint256 private constant CURRENT_FRAME_INDEX = 0x0a;
    uint256 private constant FRAME_MODE = 0x02;
    uint256 private constant FRAME_ALLOWED_SCOPE = 0x06;

    // Operations of `FrameHelper.yul`.
    uint8 private constant OP_TXPARAM = 1;
    uint8 private constant OP_FRAMEPARAM = 2;
    uint8 private constant OP_APPROVE = 3;
    uint8 private constant OP_SETSELFDELEGATE = 4;
    uint8 private constant OP_VOUCH = 5;

    bytes4 private constant SET_DELEGATE = bytes4(keccak256("setDelegate(address)"));
    bytes4 private constant REGISTER = bytes4(keccak256("register(bytes)"));
    bytes4 private constant VOUCH = bytes4(keccak256("vouch(bytes32,bytes32,bytes)"));
    bytes4 private constant SUPPORTS_INTERFACE = 0x01ffc9a7;
    bytes4 private constant IS_VALID_SIGNATURE = 0x1626ba7e;
    bytes4 private constant ON_ERC721_RECEIVED = 0x150b7a02;
    bytes4 private constant ON_ERC1155_RECEIVED = 0xf23a6e61;
    bytes4 private constant ON_ERC1155_BATCH_RECEIVED = 0xbc197c81;
    bytes4 private constant ERC1155_RECEIVER = 0x4e2312e0;
    bytes4 private constant ERC1271_FAIL = 0xffffffff;

    bytes32 private constant EIP712_DOMAIN_TYPEHASH =
        keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)");
    bytes32 private constant MESSAGE_TYPEHASH = keccak256("AccountMessage(bytes32 hash)");
    bytes32 private constant VOUCH_TYPEHASH = keccak256("Vouch(bytes32 key,bytes32 value)");
    bytes32 private constant DOMAIN_NAME_HASH = keccak256("LeanAccount");
    bytes32 private constant DOMAIN_VERSION_HASH = keccak256("1");

    address private immutable KEYSTORE;
    address private immutable FRAME_HELPER;

    constructor(address keystore, address frameHelper) {
        KEYSTORE = keystore;
        FRAME_HELPER = frameHelper;
    }

    fallback(bytes calldata data) external payable returns (bytes memory) {
        // Only a frame has this caller, so the frame instructions are available.
        if (msg.sender == ENTRY_POINT) {
            uint256 frame = _read(abi.encodePacked(OP_TXPARAM, CURRENT_FRAME_INDEX));
            if (_frameParam(frame, FRAME_MODE) == MODE_VERIFY) {
                _verify(data, _frameParam(frame, FRAME_ALLOWED_SCOPE));
                return "";
            }
        }

        if (data.length == 0) return "";
        require(data.length >= 4);
        bytes4 selector = bytes4(data);

        if (selector == SET_DELEGATE) {
            _setDelegate(data);
            return "";
        }
        if (selector == REGISTER) {
            _register(data);
            return "";
        }
        if (selector == VOUCH) {
            _vouch(data);
            return "";
        }
        if (selector == SUPPORTS_INTERFACE) {
            require(data.length >= 36);
            bytes4 id = bytes4(data[4:]);
            return abi.encode(id == SUPPORTS_INTERFACE || id == ON_ERC721_RECEIVED || id == ERC1155_RECEIVER);
        }
        if (
            selector == ON_ERC721_RECEIVED || selector == ON_ERC1155_RECEIVED || selector == ON_ERC1155_BATCH_RECEIVED
        ) {
            return abi.encode(selector);
        }
        if (selector == IS_VALID_SIGNATURE) {
            return abi.encode(_isValidSignature(data) ? IS_VALID_SIGNATURE : ERC1271_FAIL);
        }
        revert();
    }

    // ---- State-changing operations ----

    function _verify(bytes calldata auth, uint256 scope) private {
        require(_signedTransaction(auth));
        _run(abi.encodePacked(OP_APPROVE, scope));
    }

    /// @dev `data` is the ABI encoding of `setDelegate(address delegate)`, as in EIP-8571.
    function _setDelegate(bytes calldata data) private {
        require(msg.sender == address(this) && data.length >= 36);
        address delegate = abi.decode(data[4:], (address));
        require(delegate != address(0));
        // This turns off an ECDSA key that is still on, so the account must hold a full key in the keystore.
        (bool ok, bytes memory result) = KEYSTORE.staticcall(abi.encodeCall(IKeystore.signerCount, (address(this))));
        require(ok && result.length == 64);
        (, uint256 full) = abi.decode(result, (uint256, uint256));
        require(full != 0);
        _run(abi.encodePacked(OP_SETSELFDELEGATE, uint256(uint160(delegate))));
    }

    /// @dev `data` is the ABI encoding of `vouch(bytes32 key, bytes32 value, bytes auth)`. The account's own
    ///      `SENDER` frame needs a key that signed the transaction. Any other caller, such as a relayer,
    ///      needs a key that signed this vouch.
    function _vouch(bytes calldata data) private {
        require(data.length >= 132 && uint256(bytes32(data[68:])) == 0x60);
        uint256 length = uint256(bytes32(data[100:]));
        require(length <= data.length - 132);
        bytes32 key = bytes32(data[4:]);
        bytes32 value = bytes32(data[36:]);
        bytes calldata auth = data[132:132 + length];

        require(
            msg.sender == address(this)
                ? _signedTransaction(auth)
                : _signedMessage(_typedDataHash(keccak256(abi.encode(VOUCH_TYPEHASH, key, value))), auth)
        );
        _run(abi.encodePacked(OP_VOUCH, key, value));
    }

    /// @dev `data` is the ABI encoding of `register(bytes auth)`. Adds the key that `auth` names, which must
    ///      have signed the transaction. Other rows stay.
    function _register(bytes calldata data) private {
        require(msg.sender == address(this));
        require(data.length >= 68 && uint256(bytes32(data[4:])) == 0x20);
        uint256 length = uint256(bytes32(data[36:]));
        require(length >= 20 && length <= data.length - 68);
        bytes calldata auth = data[68:68 + length];

        // The account may have written the row before it moved to this code.
        if (_signedTransaction(auth)) return;

        address authenticator = address(bytes20(auth));
        (bool ok, bytes memory result) =
            authenticator.staticcall(abi.encodeCall(IAuthenticator.authenticateTransaction, (auth[20:])));
        require(ok && result.length == 32);
        // The keystore reverts for a zero id, which means that no key signed.
        (ok,) = KEYSTORE.call(abi.encodeCall(IKeystore.addSigner, (abi.decode(result, (bytes32)), 0, authenticator)));
        require(ok && _signedTransaction(auth));
    }

    // ---- ERC-1271 ----

    /// @dev `data` is the ABI encoding of `isValidSignature(bytes32 hash, bytes signature)`.
    function _isValidSignature(bytes calldata data) private view returns (bool) {
        require(data.length >= 100 && uint256(bytes32(data[36:])) == 0x40);
        uint256 length = uint256(bytes32(data[68:]));
        require(length <= data.length - 100);
        return _signedMessage(_messageHash(bytes32(data[4:])), data[100:100 + length]);
    }

    function _messageHash(bytes32 hash) private view returns (bytes32) {
        return _typedDataHash(keccak256(abi.encode(MESSAGE_TYPEHASH, hash)));
    }

    /// @dev The EIP-712 digest of a struct hash, in the domain of this account.
    function _typedDataHash(bytes32 structHash) private view returns (bytes32) {
        bytes32 domain = keccak256(
            abi.encode(EIP712_DOMAIN_TYPEHASH, DOMAIN_NAME_HASH, DOMAIN_VERSION_HASH, block.chainid, address(this))
        );
        return keccak256(abi.encodePacked(hex"1901", domain, structHash));
    }

    // ---- Keys ----

    /// @dev True if a full key of the account signed the current transaction.
    function _signedTransaction(bytes calldata auth) private view returns (bool) {
        return _isFullKey(abi.encodeCall(IKeystore.authenticateTransaction, (address(this), auth)));
    }

    /// @dev True if a full key of the account signed `hash`.
    function _signedMessage(bytes32 hash, bytes calldata auth) private view returns (bool) {
        return _isFullKey(abi.encodeCall(IKeystore.authenticate, (address(this), hash, auth)));
    }

    /// @dev Asks the keystore which key signed. A nonzero `id` with a zero `config` is a full key.
    function _isFullKey(bytes memory question) private view returns (bool) {
        (bool ok, bytes memory result) = KEYSTORE.staticcall(question);
        if (!ok || result.length != 64) return false;
        (bytes32 id, bytes32 config) = abi.decode(result, (bytes32, bytes32));
        return id != 0 && config == 0;
    }

    // ---- Frame helper ----

    function _frameParam(uint256 frame, uint256 param) private view returns (uint256) {
        return _read(abi.encodePacked(OP_FRAMEPARAM, param, frame));
    }

    function _read(bytes memory input) private view returns (uint256) {
        (bool ok, bytes memory result) = FRAME_HELPER.staticcall(input);
        require(ok && result.length == 32);
        return abi.decode(result, (uint256));
    }

    /// @dev `DELEGATECALL` keeps the account as `ADDRESS`, for which `APPROVE` and `SETSELFDELEGATE` act.
    function _run(bytes memory input) private {
        (bool ok,) = FRAME_HELPER.delegatecall(input);
        require(ok);
    }
}
