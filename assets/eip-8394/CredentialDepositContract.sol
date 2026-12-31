// SPDX-License-Identifier: CC0-1.0
pragma solidity ^0.8.20;

interface ISystemRegistry {
    function getValue(bytes32 key) external view returns (bytes32);
    function setValue(bytes32 key, bytes32 value) external;
}

interface IVerifier {
    function verify(bytes calldata key, bytes calldata message, bytes calldata proof)
        external
        view
        returns (uint256);
}

/// @notice Illustrates EIP-8394 raw calldata and registry transitions.
/// @dev Deployment, receipt extraction, and fork wiring are specified separately.
contract CredentialDepositContract {
    address private constant SYSTEM =
        0xffffFFFfFFffffffffffffffFfFFFfffFFFfFFfE;

    bytes32 private constant VALIDATOR_KEY_DOMAIN =
        keccak256("PQ validator key occupancy v1");
    bytes32 private constant BUILDER_KEY_DOMAIN =
        keccak256("PQ builder key occupancy v1");
    bytes32 private constant VALIDATOR_PROOF_DOMAIN =
        keccak256("PQ validator deposit v1");
    bytes32 private constant BUILDER_PROOF_DOMAIN =
        keccak256("PQ builder deposit v1");

    uint256 private constant KEY_SIZE = 40;
    uint256 private constant AMOUNT_SIZE = 8;
    uint256 private constant VALIDATOR_CONFIG_SIZE = 108;
    uint256 private constant BUILDER_CONFIG_SIZE = 60;
    uint256 private constant PROOF_SIZE = 2264;
    uint256 private constant MIN_DEPOSIT_GWEI = 1_000_000_000;
    uint256 private constant CAPACITY = 64;
    uint256 private constant OCCUPIED = 1;

    uint256 private inhibited = 1;
    uint256[2] private counts;
    address private immutable registry;
    address private immutable verifier;

    constructor(address registryAddress, address verifierAddress) {
        require(registryAddress != address(0) && verifierAddress != address(0));
        registry = registryAddress;
        verifier = verifierAddress;
    }

    fallback(bytes calldata input) external payable returns (bytes memory) {
        if (input.length == 0) {
            require(msg.sender == SYSTEM && msg.value == 0);
            delete counts;
            return "";
        }

        uint8 tag = uint8(input[0]);
        if (tag == 0x07 || tag == 0x08) {
            _deposit(input, tag == 0x07);
        } else if (tag == 0x09 || tag == 0x0a) {
            _topUp(input, tag == 0x09);
        } else if (tag == 0x0b) {
            _preregister(input);
        } else if (tag == 0x0c) {
            _finalize(input);
        } else if (tag == 0x80) {
            require(msg.sender == SYSTEM && msg.value == 0 && input.length == 2);
            uint8 flag = uint8(input[1]);
            require(flag <= 1);
            inhibited = flag;
        } else if (tag == 0x81 || tag == 0x82) {
            require(msg.value == 0 && input.length == 1);
            return abi.encode(inhibited == 0 ? CAPACITY - counts[tag - 0x81] : 0);
        } else {
            revert();
        }
        return "";
    }

    function _deposit(bytes calldata input, bool validator) private {
        uint256 configEnd = 1 + (validator ? VALIDATOR_CONFIG_SIZE : BUILDER_CONFIG_SIZE);
        uint256 recordEnd = configEnd + AMOUNT_SIZE;
        require(input.length == recordEnd + PROOF_SIZE);
        _reserveFunding(input[configEnd:recordEnd], validator);

        bytes calldata configuration = input[1:configEnd];
        _verify(configuration, input[recordEnd:], _digest(configuration, validator));
        bytes32 key = _registryKey(configuration[:KEY_SIZE], validator);
        require(_read(key) == 0);
        _write(key, OCCUPIED);
        _emit(input[:recordEnd]);
    }

    function _topUp(bytes calldata input, bool validator) private {
        require(input.length == 1 + KEY_SIZE + AMOUNT_SIZE);
        _reserveFunding(input[1 + KEY_SIZE:], validator);
        require(_read(_registryKey(input[1:1 + KEY_SIZE], validator)) == OCCUPIED);
        _emit(input);
    }

    function _preregister(bytes calldata input) private {
        uint256 configEnd = 1 + VALIDATOR_CONFIG_SIZE;
        require(input.length == configEnd + PROOF_SIZE);
        require(msg.value == 0 && inhibited == 0);
        bytes calldata configuration = input[1:configEnd];
        bytes32 key = _registryKey(configuration[:KEY_SIZE], true);
        require(_read(key) == 0);
        bytes32 digest = _digest(configuration, true);
        require(uint256(digest) > OCCUPIED);
        _verify(configuration, input[configEnd:], digest);
        _write(key, uint256(digest));
        _emit(input[:configEnd]);
    }

    function _finalize(bytes calldata input) private {
        uint256 configEnd = 1 + VALIDATOR_CONFIG_SIZE;
        require(input.length == configEnd + AMOUNT_SIZE);
        _reserveFunding(input[configEnd:], true);
        bytes calldata configuration = input[1:configEnd];
        bytes32 key = _registryKey(configuration[:KEY_SIZE], true);
        uint256 preregistration = _read(key);
        require(
            preregistration > OCCUPIED && preregistration == uint256(_digest(configuration, true))
        );
        _write(key, OCCUPIED);
        _emit(bytes.concat(hex"07", input[1:]));
    }

    function _reserveFunding(bytes calldata amountBytes, bool validator) private {
        uint256 amount = 0;
        for (uint256 i; i < AMOUNT_SIZE; ++i) {
            amount |= uint256(uint8(amountBytes[i])) << (8 * i);
        }
        require(amount >= MIN_DEPOSIT_GWEI && msg.value == amount * 1 gwei);

        uint256 role = validator ? 0 : 1;
        require(inhibited == 0 && counts[role] < CAPACITY);
        ++counts[role];
    }

    function _digest(bytes calldata configuration, bool validator) private view returns (bytes32) {
        bytes32 domain = validator ? VALIDATOR_PROOF_DOMAIN : BUILDER_PROOF_DOMAIN;
        return keccak256(abi.encodePacked(domain, block.chainid, configuration));
    }

    function _verify(bytes calldata configuration, bytes calldata proof, bytes32 digest)
        private
        view
    {
        bytes memory message = abi.encodePacked(digest, bytes8(0));
        (bool ok, bytes memory output) = verifier.staticcall(
            abi.encodeCall(IVerifier.verify, (configuration[:KEY_SIZE], message, proof))
        );
        require(ok && output.length == 32 && abi.decode(output, (uint256)) == 1);
    }

    function _registryKey(bytes calldata pubkey, bool validator) private pure returns (bytes32) {
        bytes32 domain = validator ? VALIDATOR_KEY_DOMAIN : BUILDER_KEY_DOMAIN;
        return keccak256(abi.encodePacked(domain, pubkey));
    }

    function _read(bytes32 key) private view returns (uint256) {
        (bool ok, bytes memory output) =
            registry.staticcall(abi.encodeCall(ISystemRegistry.getValue, (key)));
        require(ok && output.length == 32);
        return abi.decode(output, (uint256));
    }

    function _write(bytes32 key, uint256 value) private {
        require(registry.code.length != 0);
        (bool ok, bytes memory output) =
            registry.call(abi.encodeCall(ISystemRegistry.setValue, (key, bytes32(value))));
        require(ok && output.length == 0);
    }

    function _emit(bytes memory data) private {
        assembly ("memory-safe") {
            log0(add(data, 32), mload(data))
        }
    }
}
