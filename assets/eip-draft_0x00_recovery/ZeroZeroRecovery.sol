// SPDX-License-Identifier: CC0-1.0
pragma solidity ^0.8.24;

contract ZeroZeroRecovery {
    bytes32 public constant MERKLE_ROOT = 0x0000000000000000000000000000000000000000000000000000000000000000; // Network-specific

    bytes20 internal constant MESSAGE_DOMAIN = "ETH_0X00_RECOVERY_V1";
    bytes internal constant BLS_DST_PRIME = "BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_\x2b";
    uint256 internal constant WEI_PER_GWEI = 1_000_000_000;

    // BLS12-381 base field modulus p (48 bytes, left-padded to 64 bytes for precompiles)
    bytes internal constant FIELD_MODULUS =
        hex"000000000000000000000000000000001a0111ea397fe69a4b1ba7b6434bacd764774b84f38512bf6730d2a0f6b0f6241eabfffeb153ffffb9feffffffffaaab";
    // (p - 1) / 2 split into two 32-byte big-endian words
    uint256 internal constant HALF_P_HI = 0x000000000000000000000000000000000d0088f51cbff34d258dd3db21a5d66b;
    uint256 internal constant HALF_P_LO = 0xb23ba5c279c2895fb39869507b587b120f55ffff58a9ffffdcff7fffffffd555;
    // Negated G1 generator -G1 (128 bytes: x || (p - y))
    bytes internal constant NEG_G1 =
        hex"0000000000000000000000000000000017f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac586c55e83ff97a1aeffb3af00adb22c6bb"
        hex"00000000000000000000000000000000114d1d6855d545a8aa7d76c8cf2e21f267816aef1db507c96655b9d5caac42364e6f38ba0ecb751bad54dcd6b939c2ca";

    mapping(uint64 => bool) public claimed;

    function claim(
        uint64 validatorIndex,
        uint64 balanceGwei,
        address recipient,
        uint256[4] calldata pubkey,
        uint256[8] calldata signature,
        bytes32[] calldata proof
    ) external {
        require(MERKLE_ROOT != bytes32(0), "empty tree");
        require(!claimed[validatorIndex], "already claimed");
        require((pubkey[0] | pubkey[1] | pubkey[2] | pubkey[3]) != 0, "point at infinity");

        bytes32 withdrawalCredentials = _pubkeyToCredentials(pubkey);
        _verifyMerkleProof(validatorIndex, withdrawalCredentials, balanceGwei, proof);

        bytes32 message = keccak256(abi.encodePacked(MESSAGE_DOMAIN, block.chainid, address(this), recipient));
        bytes memory hm = _hashToG2(message);
        require(_verifyPairing(pubkey, hm, signature), "invalid signature");

        claimed[validatorIndex] = true;

        uint256 amountWei = uint256(balanceGwei) * WEI_PER_GWEI;
        (bool ok, ) = recipient.call{value: amountWei}("");
        require(ok, "transfer failed");
    }

    function _pubkeyToCredentials(uint256[4] calldata pubkey) internal pure returns (bytes32) {
        uint128 xHi = uint128(pubkey[0]) | (uint128(1) << 127); // c_flag = 1, b_flag = 0
        if (pubkey[2] > HALF_P_HI || (pubkey[2] == HALF_P_HI && pubkey[3] > HALF_P_LO)) {
            xHi |= uint128(1) << 125; // a_flag = 1
        }
        bytes32 digest = sha256(abi.encodePacked(xHi, pubkey[1]));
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
        uint256[4] calldata pubkey,
        bytes memory hm,
        uint256[8] calldata signature
    ) internal view returns (bool) {
        bytes memory input = bytes.concat(abi.encode(pubkey), hm, NEG_G1, abi.encode(signature));
        bytes memory out = _staticcall(address(0x0f), input, 32);
        return abi.decode(out, (uint256)) == 1;
    }

    function _staticcall(address target, bytes memory input, uint256 expectedLen) internal view returns (bytes memory) {
        (bool ok, bytes memory out) = target.staticcall(input);
        require(ok && out.length == expectedLen, "precompile failed");
        return out;
    }
}
