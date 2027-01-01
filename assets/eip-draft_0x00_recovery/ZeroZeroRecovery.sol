// SPDX-License-Identifier: CC0-1.0
pragma solidity ^0.8.24;

contract ZeroZeroRecovery {
    bytes32 public constant MERKLE_ROOT = 0x0000000000000000000000000000000000000000000000000000000000000000; // Network-specific
    uint256 public constant TREE_DEPTH = 0; // Network-specific

    bytes20 internal constant MESSAGE_DOMAIN = "ETH_0X00_RECOVERY_V1";
    bytes internal constant BLS_DST_PRIME = "BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_\x2b";
    uint256 internal constant WEI_PER_GWEI = 1_000_000_000;

    // BLS12-381 base field modulus p (48 bytes, left-padded to 64 bytes for precompiles)
    bytes internal constant FIELD_MODULUS =
        hex"000000000000000000000000000000001a0111ea397fe69a4b1ba7b6434bacd764774b84f38512bf6730d2a0f6b0f6241eabfffeb153ffffb9feffffffffaaab";
    // (p - 1) / 2 (64 bytes)
    bytes internal constant HALF_FIELD_MODULUS =
        hex"000000000000000000000000000000000d0088f51cbff34d258dd3db21a5d66bb23ba5c279c2895fb39869507b587b120f55ffff58a9ffffdcff7fffffffd555";
    // Negated G1 generator -G1 (128 bytes: x || (p - y))
    bytes internal constant NEG_G1 =
        hex"0000000000000000000000000000000017f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac586c55e83ff97a1aeffb3af00adb22c6bb"
        hex"00000000000000000000000000000000114d1d6855d545a8aa7d76c8cf2e21f267816aef1db507c96655b9d5caac42364e6f38ba0ecb751bad54dcd6b939c2ca";

    mapping(uint64 => bool) private _claimed;

    function isClaimed(uint64 validatorIndex) external view returns (bool) {
        return _claimed[validatorIndex];
    }

    function claim(
        uint64 validatorIndex,
        uint64 balanceGwei,
        address recipient,
        bytes calldata pubkey,
        bytes calldata signature,
        bytes32[] calldata proof
    ) external {
        require(MERKLE_ROOT != bytes32(0), "empty tree");
        require(!_claimed[validatorIndex], "already claimed");
        require(balanceGwei > 0, "zero balance");
        require(pubkey.length == 128, "invalid pubkey length");
        require(signature.length == 256, "invalid signature length");
        require(proof.length == TREE_DEPTH, "invalid proof length");

        bytes32 withdrawalCredentials = _pubkeyToCredentials(pubkey);
        _verifyMerkleProof(validatorIndex, withdrawalCredentials, balanceGwei, proof);

        bytes32 message = keccak256(
            abi.encodePacked(MESSAGE_DOMAIN, block.chainid, address(this), validatorIndex, recipient)
        );
        bytes memory hm = _hashToG2(message);
        require(_verifyPairing(pubkey, hm, signature), "invalid signature");

        _claimed[validatorIndex] = true;

        uint256 amountWei = uint256(balanceGwei) * WEI_PER_GWEI;
        (bool ok, ) = recipient.call{value: amountWei}("");
        require(ok, "transfer failed");
    }

    function _pubkeyToCredentials(bytes calldata pubkey) internal pure returns (bytes32) {
        bytes calldata x = pubkey[0:64];
        bytes calldata y = pubkey[64:128];

        require(_ltBytes64(x, FIELD_MODULUS) && _ltBytes64(y, FIELD_MODULUS), "non-canonical Fp");
        require(!(_isZero64(x) && _isZero64(y)), "point at infinity");

        bytes memory compressed = new bytes(48);
        for (uint256 i = 0; i < 48; i++) {
            compressed[i] = x[16 + i];
        }
        uint8 flags = 0x80; // c_flag = 1, b_flag = 0
        if (_gtBytes64(y, HALF_FIELD_MODULUS)) {
            flags |= 0x20; // a_flag = 1
        }
        compressed[0] = bytes1(uint8(compressed[0]) | flags);

        bytes32 digest = sha256(compressed);
        return bytes32(uint256(digest) & ((uint256(1) << 248) - 1));
    }

    function _verifyMerkleProof(
        uint64 validatorIndex,
        bytes32 withdrawalCredentials,
        uint64 balanceGwei,
        bytes32[] calldata proof
    ) internal pure {
        bytes32 node = keccak256(abi.encodePacked(bytes1(0x00), validatorIndex, withdrawalCredentials, balanceGwei));
        for (uint256 i = 0; i < proof.length; i++) {
            bytes32 sibling = proof[i];
            if (node <= sibling) {
                node = keccak256(abi.encodePacked(bytes1(0x01), node, sibling));
            } else {
                node = keccak256(abi.encodePacked(bytes1(0x01), sibling, node));
            }
        }
        require(node == MERKLE_ROOT, "invalid proof");
    }

    function _hashToG2(bytes32 message) internal view returns (bytes memory) {
        // RFC 9380 expand_message_xmd(message, BLS_DST, 256)
        bytes32 b0 = sha256(
            abi.encodePacked(bytes32(0), bytes32(0), message, bytes2(0x0100), bytes1(0x00), BLS_DST_PRIME)
        );
        bytes32[8] memory blocks;
        blocks[0] = sha256(abi.encodePacked(b0, bytes1(0x01), BLS_DST_PRIME));
        for (uint256 i = 1; i < 8; i++) {
            blocks[i] = sha256(abi.encodePacked(b0 ^ blocks[i - 1], bytes1(uint8(i + 1)), BLS_DST_PRIME));
        }

        bytes memory u0 = abi.encodePacked(
            _modP(abi.encodePacked(blocks[0], blocks[1])),
            _modP(abi.encodePacked(blocks[2], blocks[3]))
        );
        bytes memory u1 = abi.encodePacked(
            _modP(abi.encodePacked(blocks[4], blocks[5])),
            _modP(abi.encodePacked(blocks[6], blocks[7]))
        );

        bytes memory q0 = _staticcall(address(0x11), u0, 256);
        bytes memory q1 = _staticcall(address(0x11), u1, 256);
        return _staticcall(address(0x0d), abi.encodePacked(q0, q1), 256);
    }

    function _modP(bytes memory x64) internal view returns (bytes memory) {
        bytes memory input = abi.encodePacked(
            uint256(64),
            uint256(1),
            uint256(64),
            x64,
            bytes1(0x01),
            FIELD_MODULUS
        );
        return _staticcall(address(0x05), input, 64);
    }

    function _verifyPairing(
        bytes calldata pubkey,
        bytes memory hm,
        bytes calldata signature
    ) internal view returns (bool) {
        bytes memory input = abi.encodePacked(pubkey, hm, NEG_G1, signature);
        bytes memory out = _staticcall(address(0x0f), input, 32);
        return abi.decode(out, (uint256)) == 1;
    }

    function _staticcall(address target, bytes memory input, uint256 expectedLen) internal view returns (bytes memory) {
        (bool ok, bytes memory out) = target.staticcall(input);
        require(ok && out.length == expectedLen, "precompile failed");
        return out;
    }

    function _ltBytes64(bytes calldata a, bytes memory b) internal pure returns (bool) {
        for (uint256 i = 0; i < 64; i++) {
            if (a[i] != b[i]) return uint8(a[i]) < uint8(b[i]);
        }
        return false;
    }

    function _gtBytes64(bytes calldata a, bytes memory b) internal pure returns (bool) {
        for (uint256 i = 0; i < 64; i++) {
            if (a[i] != b[i]) return uint8(a[i]) > uint8(b[i]);
        }
        return false;
    }

    function _isZero64(bytes calldata a) internal pure returns (bool) {
        for (uint256 i = 0; i < 64; i++) {
            if (a[i] != 0) return false;
        }
        return true;
    }
}
