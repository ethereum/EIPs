import EIP8337.Ann

/-!
# The record and the checker

A *record* says of the code what validation learns of it.  The
*checker* tests a few conditions at each instruction the record
marks, each of them about that instruction and the ones control
passes to from it.

The conditions are written as propositions.  Each can be decided by
computing, so the checker is: decide them.
-/

namespace EIP8337
open Ann

/-- What validation learns of the code. -/
structure Record where
  /-- Of each *reachable* *instruction*: its *stack offset* and the
  *entry* of its *subroutine*. -/
  mark : Nat → Option (Int × Nat)
  /-- Of each *entry* that returns: its *net stack effect*. -/
  net : Nat → Option Int
  /-- Of each *entry*: its *demand*. -/
  demand : Nat → Nat
  /-- Of each *entry*: whether it is a *top-level entry*. -/
  top : Nat → Bool

/-- If there is a value, it satisfies `p`. -/
def whenSome {α : Type} (o : Option α) (p : α → Prop) : Prop :=
  match o with
  | none => True
  | some v => p v

/-- There is a value, and it satisfies `p`. -/
def needSome {α : Type} (o : Option α) (p : α → Prop) : Prop :=
  match o with
  | none => False
  | some v => p v

instance {α : Type} (o : Option α) (p : α → Prop) [∀ v, Decidable (p v)] :
    Decidable (whenSome o p) :=
  match o with
  | none => isTrue trivial
  | some v => inferInstanceAs (Decidable (p v))

instance {α : Type} (o : Option α) (p : α → Prop) [∀ v, Decidable (p v)] :
    Decidable (needSome o p) :=
  match o with
  | none => isFalse (fun h => h)
  | some v => inferInstanceAs (Decidable (p v))

/-- Control passes from the subroutine of entry `e` into the one of
entry `j`, by a jump or by falling, with the stack `d` above its depth
at `e`.  Then: if `j` returns, `e` returns through it, with `j`'s net
and `d` more; what `j` demands beyond `d`, `e` demands, if `j` demands
anything; and `j` is top-level if `e` is. -/
def Link (r : Record) (e j : Nat) (d : Int) : Prop :=
  whenSome (r.net j) (fun v => r.net e = some (d + v))
  ∧ (r.demand j ≠ 0 → (r.demand j : Int) - d ≤ (r.demand e : Int))
  ∧ (r.top e = true → r.top j = true)

instance (r : Record) (e j : Nat) (d : Int) : Decidable (Link r e j d) := by
  unfold Link; infer_instance

/-- Control may pass to position `j` with stack offset `o` in the
subroutine of entry `e`.  If `j` is past the end of the code,
execution stops there.  If it is a `CALLDEST`, a subroutine begins:
it is marked as its own entry, at offset zero, and linked to `e`.
Otherwise it is marked with that offset and that entry. -/
def Flows (code : Code) (r : Record) (j : Nat) (o : Int) (e : Nat) : Prop :=
  j < code.size →
    if opAt code j = CALLDEST then r.mark j = some (0, j) ∧ Link r e j o
    else r.mark j = some (o, e)

instance (code : Code) (r : Record) (j : Nat) (o : Int) (e : Nat) :
    Decidable (Flows code r j o e) := by
  unfold Flows; infer_instance

/-- The stack offset after the instruction at `pc`, if it was `o` before. -/
def offAfter (code : Code) (pc : Nat) (o : Int) : Int :=
  o + ((infoAt code pc).pushes : Int) - ((infoAt code pc).pops : Int)

/-- The conditions on an instruction at `pc` marked with stack offset
`o` and entry `e`. -/
def GoodMark (code : Code) (r : Record) (pc : Nat) (o : Int) (e : Nat) : Prop :=
  -- it is a valid opcode,
  (infoAt code pc).size ≠ 0
  ∧ e < code.size
  -- and what it removes lies within its subroutine's demand.
  ∧ ((infoAt code pc).pops : Int) - o ≤ (r.demand e : Int)
  -- If it does not end its block, control passes to the next.
  ∧ ((infoAt code pc).term = false →
      Flows code r (pc + (infoAt code pc).size) (offAfter code pc o) e)
  -- A jump: a `PUSH` before it, of a proper label, and control passes there.
  ∧ ((opAt code pc = JUMP ∨ opAt code pc = JUMPI) →
      needSome (destination code pc) fun d =>
        d < code.size ∧ Instruction code d
        ∧ (opAt code d = JUMPDEST ∨ opAt code d = CALLDEST)
        ∧ Flows code r d (offAfter code pc o) e)
  -- A call: a `PUSH` before it, of a `CALLDEST`, marked as an entry.
  -- What the callee demands beyond the caller's offset, the caller
  -- demands.  If the callee returns, control passes to the next
  -- instruction, the callee's net added.
  ∧ (opAt code pc = CALLSUB →
      needSome (destination code pc) fun d =>
        d < code.size ∧ Instruction code d ∧ opAt code d = CALLDEST
        ∧ r.mark d = some (0, d)
        ∧ (r.demand d : Int) - offAfter code pc o ≤ (r.demand e : Int)
        ∧ whenSome (r.net d) fun v =>
            Flows code r (pc + 1) (offAfter code pc o + v) e)
  -- A return: the offset here is the entry's net, and the entry is
  -- not top-level, so there is an address to return to.
  ∧ (opAt code pc = RETURNSUB → r.net e = some o ∧ r.top e = false)

instance (code : Code) (r : Record) (pc : Nat) (o : Int) (e : Nat) :
    Decidable (GoodMark code r pc o e) := by
  unfold GoodMark; infer_instance

/-- The conditions at `pc`, if the record marks it. -/
def GoodAt (code : Code) (r : Record) (pc : Nat) : Prop :=
  whenSome (r.mark pc) fun m => GoodMark code r pc m.1 m.2

instance (code : Code) (r : Record) (pc : Nat) : Decidable (GoodAt code r pc) := by
  unfold GoodAt; infer_instance

/-- A record is good for a code: the code is not empty; the first
instruction is marked as an entry, at stack offset zero; that entry is
top-level, with nothing on the stack to demand; no demand exceeds the
limit; and the conditions hold at every instruction the record marks. -/
def Good (code : Code) (limit : Nat) (r : Record) : Prop :=
  code.size ≠ 0
  ∧ r.mark 0 = some (0, 0)
  ∧ r.top 0 = true
  ∧ r.demand 0 = 0
  ∧ (∀ e, e < code.size → r.demand e ≤ limit)
  ∧ (∀ pc, pc < code.size → GoodAt code r pc)

instance (code : Code) (limit : Nat) (r : Record) : Decidable (Good code limit r) := by
  unfold Good; infer_instance

/-- The checker. -/
def check (code : Code) (limit : Nat) (r : Record) : Bool :=
  decide (Good code limit r)

end EIP8337
