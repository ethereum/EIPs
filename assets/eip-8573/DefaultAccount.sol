// SPDX-License-Identifier: CC0-1.0
pragma solidity 0.8.30;

interface IKeystore {
    struct Signer {
        bytes32 id;
        bytes12 config;
        address authenticator;
    }

    function authenticate(address account, bytes32 hash, bytes calldata signature)
        external
        view
        returns (bytes32 id, bytes12 config);
    function signer(address account, bytes32 id) external view returns (bytes12 config, address authenticator);
    function setSigners(Signer[] calldata list) external;
}

/// @notice Reference implementation of the default account contract. Accounts run it through the delegation
///         `0xef0101 || address(DefaultAccount)`, so `address(this)` is the account.
/// @dev Solidity cannot emit the frame instructions or `SETSELFDELEGATE`, so they run in `FrameHelper.yul`.
///      All calls enter through `fallback`: the data of a `VERIFY` frame has no selector, and a key could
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
    uint8 private constant OP_HASCLAIM = 3;
    uint8 private constant OP_APPROVE = 4;
    uint8 private constant OP_SETSELFDELEGATE = 5;
    uint8 private constant OP_VOUCH = 6;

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
    /// @dev `keccak256(DEFAULT_PQ_ACCOUNT_INDICATOR)`.
    bytes32 private immutable INDICATOR_HASH;

    constructor(address keystore, address frameHelper) {
        KEYSTORE = keystore;
        FRAME_HELPER = frameHelper;
        INDICATOR_HASH = keccak256(abi.encodePacked(hex"ef0101", address(this)));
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
            _register(data[4:]);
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

    function _verify(bytes calldata keyData, uint256 scope) private {
        require(_isAuthorized(keyData, 0));
        _run(abi.encodePacked(OP_APPROVE, scope));
    }

    /// @dev `data` is `selector || delegate (20 bytes)`.
    function _setDelegate(bytes calldata data) private {
        require(msg.sender == address(this) && data.length == 24);
        address delegate = address(bytes20(data[4:]));
        require(delegate != address(0));
        // An `0xef0100` delegation must not disable the ECDSA key here, since no other key may be registered.
        require(address(this).codehash == INDICATOR_HASH);
        _run(abi.encodePacked(OP_SETSELFDELEGATE, uint256(uint160(delegate))));
    }

    /// @dev `data` is the ABI encoding of `vouch(bytes32 key, bytes32 value, bytes keyData)`. The account's own
    ///      `SENDER` frame needs the keys to have signed the transaction. Any other caller, such as a relayer,
    ///      needs a `PROOF` frame in which the keys signed this vouch.
    function _vouch(bytes calldata data) private {
        require(data.length >= 132 && uint256(bytes32(data[68:])) == 0x60);
        uint256 length = uint256(bytes32(data[100:]));
        require(length <= data.length - 132);
        bytes32 key = bytes32(data[4:]);
        bytes32 value = bytes32(data[36:]);

        bytes32 message = msg.sender == address(this)
            ? bytes32(0)
            : _typedDataHash(keccak256(abi.encode(VOUCH_TYPEHASH, key, value)));
        require(_isAuthorized(data[132:132 + length], message));
        _run(abi.encodePacked(OP_VOUCH, key, value));
    }

    function _register(bytes calldata keyData) private {
        require(msg.sender == address(this));
        (bytes32 id, address authenticator) = _parseKey(keyData);
        require(id != 0);
        IKeystore.Signer[] memory list = new IKeystore.Signer[](1);
        list[0] = IKeystore.Signer(id, 0, authenticator);
        (bool ok,) = KEYSTORE.call(abi.encodeCall(IKeystore.setSigners, (list)));
        require(ok);
        require(_isAuthorized(keyData, 0));
    }

    // ---- ERC-1271 ----

    /// @dev `data` is the ABI encoding of `isValidSignature(bytes32 hash, bytes signature)`.
    function _isValidSignature(bytes calldata data) private view returns (bool) {
        require(data.length >= 100 && uint256(bytes32(data[36:])) == 0x40);
        uint256 length = uint256(bytes32(data[68:]));
        require(length <= data.length - 100);
        bytes calldata signature = data[100:100 + length];
        if (length < 20) return false;

        bytes32 message = _messageHash(bytes32(data[4:]));
        // Twenty zero bytes: the signatures are in the `PROOF` frames of this transaction.
        if (bytes20(signature) == 0) return _isAuthorized(signature[20:], message);

        (bool ok, bytes memory result) =
            KEYSTORE.staticcall(abi.encodeCall(IKeystore.authenticate, (address(this), message, signature)));
        if (!ok || result.length != 64) return false;
        (bytes32 id, bytes32 config) = abi.decode(result, (bytes32, bytes32));
        return id != 0 && config == 0;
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

    /// @dev True if the account holds the row of `keyData` and the transaction proves that every key in it
    ///      signed `message`. A zero `message` stands for the signature hash.
    function _isAuthorized(bytes calldata keyData, bytes32 message) private view returns (bool) {
        (bytes32 id, address authenticator) = _parseKey(keyData);
        if (id == 0) return false;

        (bool ok, bytes memory result) = KEYSTORE.staticcall(abi.encodeCall(IKeystore.signer, (address(this), id)));
        if (!ok || result.length != 64) return false;
        (bytes32 config, bytes32 rowAuthenticator) = abi.decode(result, (bytes32, bytes32));
        if (config != 0 || rowAuthenticator != bytes32(uint256(uint160(authenticator)))) return false;

        for (uint256 at = 20; at < keyData.length;) {
            uint256 end = at + 22 + uint8(keyData[at + 20]);
            if (!_hasClaim(address(bytes20(keyData[at:])), keyData[at + 20:end], message)) return false;
            at = end;
        }
        return true;
    }

    /// @dev `lengthsAndKey` is `k (1) || m (1) || key (k)`. A message longer than 32 bytes is padded with zeros.
    function _hasClaim(address verifier, bytes calldata lengthsAndKey, bytes32 message) private view returns (bool) {
        bytes memory padding = new bytes(uint8(lengthsAndKey[1]) - 32);
        return _read(
            abi.encodePacked(OP_HASCLAIM, uint256(uint160(verifier)), lengthsAndKey, message, padding)
        ) == 1;
    }

    /// @dev `keyData` is `authenticator || entry || entry || ...`, with
    ///      `entry = verifier (20) || k (1) || m (1) || key (k)`. Returns a zero `id` if it does not parse.
    function _parseKey(bytes calldata keyData) private pure returns (bytes32 id, address authenticator) {
        if (keyData.length <= 20) return (0, address(0));
        authenticator = address(bytes20(keyData));
        if (authenticator == address(0)) return (0, address(0));

        for (uint256 at = 20; at < keyData.length;) {
            if (at + 22 > keyData.length) return (0, address(0));
            uint256 k = uint8(keyData[at + 20]);
            uint256 m = uint8(keyData[at + 21]);
            if (k < 32 || k > 64 || (m != 32 && m != 40)) return (0, address(0));
            uint256 end = at + 22 + k;
            if (end > keyData.length) return (0, address(0));
            // The two words overlap and together cover the 32 to 64 bytes of the key.
            if (bytes32(keyData[at + 22:]) | bytes32(keyData[end - 32:]) == 0) return (0, address(0));
            at = end;
        }
        id = keccak256(keyData[20:]);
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
