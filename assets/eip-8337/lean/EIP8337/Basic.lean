import EIP8337.Opcodes

/-!
# Code and its instructions

The first of EIP-8337's definitions: what the code is, and which of
its bytes are *instructions*.
-/

namespace EIP8337

/-- Code: a sequence of bytes.  Here, the bytes after the *header*. -/
abbrev Code := Array UInt8

/-- The opcode at a position.  Past the end of the code it reads as
zero, as at runtime. -/
def opAt (code : Code) (pc : Nat) : Nat :=
  if h : pc < code.size then code[pc].toNat else 0

/-- What validation needs to know of the opcode at a position. -/
def infoAt (code : Code) (pc : Nat) : OpInfo := opcodeInfo (opAt code pc)

def isPush (op : Nat) : Bool := decide (PUSH0 ≤ op ∧ op ≤ PUSH32)

/-- The bytes a byte occupies when it is read as an instruction: itself,
and a `PUSH`'s immediate data.  This is the step of JUMPDEST analysis. -/
def width (op : Nat) : Nat :=
  1 + (if PUSH0 < op ∧ op ≤ PUSH32 then op - PUSH0 else 0)

/-- The immediate value of the `PUSH` at `pc`, zero-padded past the end
of the code. -/
def pushValue (code : Code) (pc : Nat) : Nat :=
  (List.range (opAt code pc - PUSH0)).foldl
    (fun acc k => acc * 256 + opAt code (pc + 1 + k)) 0

/-- JUMPDEST analysis: the sequential scan.  The positions it stops at,
from `i`, in at most `fuel` steps. -/
def scanList (code : Code) : Nat → Nat → List Nat
  | 0, _ => []
  | fuel + 1, i =>
    if i < code.size then i :: scanList code fuel (i + width (opAt code i))
    else []

/-- The positions the scan stops at, from the first byte. -/
def instructions (code : Code) : List Nat := scanList code code.size 0

/-- ***instruction***: "a byte of code that is not immediate data, as
the sequential scan from the first byte after the *header* — JUMPDEST
analysis — determines."  `Instruction code pc`: the scan stops at `pc`.

The opcode table is the reference validator's: through Prague, with
EIP-7979's three.  Its only immediate data is a `PUSH`'s.  EIP-8024's
immediates are not in it. -/
def Instruction (code : Code) (pc : Nat) : Prop := pc ∈ instructions code

instance (code : Code) (pc : Nat) : Decidable (Instruction code pc) :=
  inferInstanceAs (Decidable (pc ∈ instructions code))

/-- The ***destination*** of a jump or call at `pc`: "immediately
preceded by a `PUSH`, whose immediate value is the destination".  The
value pushed by the instruction before `pc`, if that instruction is a
`PUSH`.  A `PUSH` is at most 33 bytes. -/
def destination (code : Code) (pc : Nat) : Option Nat :=
  (List.range 33).findSome? fun k =>
    let w := k + 1
    if w ≤ pc ∧ Instruction code (pc - w)
        ∧ isPush (opAt code (pc - w)) = true
        ∧ width (opAt code (pc - w)) = w
    then some (pushValue code (pc - w)) else none

end EIP8337
