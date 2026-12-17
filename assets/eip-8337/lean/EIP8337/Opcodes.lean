/-!
# The opcode table

What validation needs to know of each opcode: `opcodes.py`, among
EIP-8337's assets, line for line.  Current through the Prague fork,
plus the three instructions of EIP-7979.
-/

namespace EIP8337

def JUMP : Nat := 0x56
def JUMPI : Nat := 0x57
def JUMPDEST : Nat := 0x5B
def CALLDEST : Nat := 0xBB
def CALLSUB : Nat := 0xBC
def RETURNSUB : Nat := 0xBF
def PUSH0 : Nat := 0x5F
def PUSH32 : Nat := 0x7F

/-- An opcode's size in bytes, its immediate included; the items it
removes from the stack and the items it adds; and whether it ends its
block, so that execution cannot fall through to the next instruction.
A size of zero means the opcode is not valid. -/
structure OpInfo where
  size : Nat
  pops : Nat
  pushes : Nat
  term : Bool
  deriving Repr, DecidableEq

def opcodeInfo (op : Nat) : OpInfo :=
  if PUSH0 ≤ op ∧ op ≤ PUSH32 then ⟨op - PUSH0 + 1, 0, 1, false⟩
  else if 0x80 ≤ op ∧ op ≤ 0x8F then ⟨1, op - 0x7F, op - 0x7F + 1, false⟩   -- DUP1..DUP16
  else if 0x90 ≤ op ∧ op ≤ 0x9F then ⟨1, op - 0x8F + 1, op - 0x8F + 1, false⟩ -- SWAP1..SWAP16
  else if 0xA0 ≤ op ∧ op ≤ 0xA4 then ⟨1, op - 0xA0 + 2, 0, false⟩           -- LOG0..LOG4
  else if op = 0x00 then ⟨1, 0, 0, true⟩                                    -- STOP
  -- binary operations: ADD..SMOD, EXP, SIGNEXTEND; LT..EQ, AND, OR, XOR;
  -- BYTE..SAR, KECCAK256
  else if [0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0A, 0x0B,
           0x10, 0x11, 0x12, 0x13, 0x14, 0x16, 0x17, 0x18,
           0x1A, 0x1B, 0x1C, 0x1D, 0x20].contains op then ⟨1, 2, 1, false⟩
  else if op = 0x08 ∨ op = 0x09 then ⟨1, 3, 1, false⟩                       -- ADDMOD, MULMOD
  -- unary operations: ISZERO, NOT, BALANCE, CALLDATALOAD, EXTCODESIZE,
  -- EXTCODEHASH, BLOCKHASH, BLOBHASH, MLOAD, SLOAD, TLOAD
  else if [0x15, 0x19, 0x31, 0x35, 0x3B, 0x3F, 0x40, 0x49, 0x51, 0x54,
           0x5C].contains op then ⟨1, 1, 1, false⟩
  -- push one item: ADDRESS..RETURNDATASIZE, COINBASE..BASEFEE,
  -- BLOBBASEFEE, PC, MSIZE, GAS
  else if [0x30, 0x32, 0x33, 0x34, 0x36, 0x38, 0x3A, 0x3D,
           0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x4A,
           0x58, 0x59, 0x5A].contains op then ⟨1, 0, 1, false⟩
  -- CALLDATACOPY, CODECOPY, RETURNDATACOPY, MCOPY
  else if [0x37, 0x39, 0x3E, 0x5E].contains op then ⟨1, 3, 0, false⟩
  else if op = 0x3C then ⟨1, 4, 0, false⟩                                   -- EXTCODECOPY
  else if op = 0x50 then ⟨1, 1, 0, false⟩                                   -- POP
  -- MSTORE, MSTORE8, SSTORE, TSTORE
  else if [0x52, 0x53, 0x55, 0x5D].contains op then ⟨1, 2, 0, false⟩
  else if op = JUMP then ⟨1, 1, 0, true⟩
  else if op = JUMPI then ⟨1, 2, 0, false⟩
  else if op = JUMPDEST then ⟨1, 0, 0, false⟩
  else if op = CALLSUB then ⟨1, 1, 0, true⟩
  else if op = CALLDEST then ⟨1, 0, 0, false⟩
  else if op = RETURNSUB then ⟨1, 0, 0, true⟩
  else if op = 0xF0 then ⟨1, 3, 1, false⟩                                   -- CREATE
  else if op = 0xF5 then ⟨1, 4, 1, false⟩                                   -- CREATE2
  else if op = 0xF1 ∨ op = 0xF2 then ⟨1, 7, 1, false⟩                       -- CALL, CALLCODE
  else if op = 0xF4 ∨ op = 0xFA then ⟨1, 6, 1, false⟩                       -- DELEGATECALL, STATICCALL
  else if op = 0xF3 ∨ op = 0xFD then ⟨1, 2, 0, true⟩                        -- RETURN, REVERT
  else if op = 0xFE then ⟨1, 0, 0, true⟩                                    -- INVALID
  else if op = 0xFF then ⟨1, 1, 0, true⟩                                    -- SELFDESTRUCT
  else ⟨0, 0, 0, false⟩

/-! The table is the same table as `opcodes.py`: this sum over all 256
opcodes, and the count of valid ones, were computed from the Python. -/

def tableSum : Nat :=
  (List.range 256).foldl (fun acc op =>
    let i := opcodeInfo op
    acc + (op + 1) * (i.size * 1000000 + i.pops * 10000 + i.pushes * 100
                      + (if i.term then 1 else 0))) 0

def validCount : Nat :=
  ((List.range 256).filter (fun op => (opcodeInfo op).size ≠ 0)).length

#eval (tableSum, validCount)   -- (78336089178, 152)
#guard tableSum == 78336089178
#guard validCount == 152

/-- The checker is alive. -/
theorem smoke : 2 + 2 = 4 := rfl

end EIP8337
