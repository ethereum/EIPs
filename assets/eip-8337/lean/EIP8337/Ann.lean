import EIP8337.Basic

/-!
# Paths with notes

Proof machinery.  `Spec.lean` states the EIP; this file states the
same things in the form the proofs work with, and `Bridge.lean` proves
that the two agree.

Here a path carries notes: beside where control is, the *entry* of the
*subroutine* it is in and the depth of the *data stack* at that
*entry*; and beside each return address, the notes to restore when the
address is popped.  The definitions are then read off the notes.
Everything is in the namespace `Ann`.
-/

namespace EIP8337
namespace Ann

/-- An item of the ***return stack***: "the stack of return addresses,
pushed only by `CALLSUB`, popped only by `RETURNSUB`".  Beside the
address, a note of what the path will want when the address is popped. -/
structure Return where
  /-- The return address: the position after the `CALLSUB`. -/
  address : Nat
  /-- The caller's *entry*, -/
  entry : Nat
  /-- and the depth of the *data stack* at it. -/
  entryDepth : Nat
  /-- The *entry* that was called. -/
  callee : Nat
  /-- The depth of the *data stack* as the call was made, its
  destination popped. -/
  depth : Nat

/-- Where a *path* stands. -/
structure State where
  /-- ***PC***: "the position in the code, the index of the next
  *instruction* to execute". -/
  pc : Nat
  /-- The depth of the ***data stack***: "the number of items on it". -/
  depth : Nat
  /-- The *entry* of the *subroutine* that control is in: the *entry*
  it last arrived at and has not returned from, -/
  entry : Nat
  /-- and the depth of the *data stack* at that *entry*. -/
  entryDepth : Nat
  /-- The ***return stack***, the latest call first. -/
  returnStack : List Return

/-- ***stack offset***: "the depth of the *data stack* there, minus its
depth at the *entry* of its *subroutine*". -/
def State.stackOffset (s : State) : Int :=
  (s.depth : Int) - (s.entryDepth : Int)

/-- Control arrives at `pc`.  "Control may arrive at a `CALLDEST` by a
call, by a jump, or by falling through", and there a *subroutine*
begins: the `CALLDEST` is its *entry*. -/
def arrive (code : Code) (pc depth entry entryDepth : Nat)
    (returnStack : List Return) : State :=
  if opAt code pc = CALLDEST then
    { pc := pc, depth := depth, entry := pc, entryDepth := depth,
      returnStack := returnStack }
  else
    { pc := pc, depth := depth, entry := entry, entryDepth := entryDepth,
      returnStack := returnStack }

/-- ***control flow***: "the possible transfers of control: which
*instruction* may execute after which — the next in sequence, or a
jump's or call's destination."  `ControlFlow code s t`: from `s`,
control may pass to `t`. -/
inductive ControlFlow (code : Code) : State → State → Prop
  /-- An instruction that does not end its block passes control to the
  next in sequence.  `JUMPI` is one: this is the arm not taken. -/
  | fall {s : State} :
      s.pc < code.size → (infoAt code s.pc).term = false →
      ControlFlow code s (arrive code (s.pc + (infoAt code s.pc).size)
        (s.depth - (infoAt code s.pc).pops + (infoAt code s.pc).pushes)
        s.entry s.entryDepth s.returnStack)
  /-- A `JUMP`, or a `JUMPI` taken, passes control to its destination. -/
  | jump {s : State} {dest : Nat} :
      (opAt code s.pc = JUMP ∨ opAt code s.pc = JUMPI) →
      destination code s.pc = some dest →
      ControlFlow code s (arrive code dest (s.depth - (infoAt code s.pc).pops)
        s.entry s.entryDepth s.returnStack)
  /-- A `CALLSUB` pushes its return address and enters the *subroutine*
  at its destination. -/
  | call {s : State} {dest : Nat} :
      opAt code s.pc = CALLSUB → destination code s.pc = some dest →
      ControlFlow code s
        { pc := dest, depth := s.depth - 1, entry := dest,
          entryDepth := s.depth - 1,
          returnStack := ({ address := s.pc + 1, entry := s.entry,
                            entryDepth := s.entryDepth, callee := dest,
                            depth := s.depth - 1 } : Return)
                         :: s.returnStack }
  /-- A `RETURNSUB` pops a return address and passes control to it, in
  the caller's *subroutine*. -/
  | ret {s : State} {f : Return} {rest : List Return} :
      opAt code s.pc = RETURNSUB → s.returnStack = f :: rest →
      ControlFlow code s (arrive code f.address s.depth f.entry f.entryDepth rest)

/-- Where *execution* begins: "beginning at the first *instruction*
after the *header*", both stacks empty.  The first *instruction* is an
*entry*. -/
def start : State :=
  { pc := 0, depth := 0, entry := 0, entryDepth := 0, returnStack := [] }

/-- ***path***: "a possible sequence of executed *instructions*,
starting at the first *instruction*".  `Path code s`: a path leads to
`s`. -/
inductive Path (code : Code) : State → Prop
  | first : Path code start
  | step {s t : State} : Path code s → ControlFlow code s t → Path code t

/-- ***reachable***: "on some *path*". -/
def Reachable (code : Code) (pc : Nat) : Prop :=
  ∃ s, Path code s ∧ s.pc = pc ∧ pc < code.size

/-- ***entry***: "a `CALLDEST`, or the first *instruction* after the
*header*, where *execution* begins."  Bytes on no path are data, so an
entry is *reachable*. -/
def Entry (code : Code) (e : Nat) : Prop :=
  Reachable code e ∧ (e = 0 ∨ opAt code e = CALLDEST)

/-- ***subroutine***: "the code an *entry* owns: everything *reachable*
from it without passing through a `CALLDEST` on the way, a `CALLSUB`
that returns counting as a step to the *instruction* after it."
`Subroutine code e pc`: the instruction at `pc` is in the subroutine
of `e`: on some path, control is at `pc`, in `e`. -/
def Subroutine (code : Code) (e pc : Nat) : Prop :=
  ∃ s, Path code s ∧ s.entry = e ∧ s.pc = pc ∧ pc < code.size

/-- ***top-level entry***: "the *entry* where *execution* begins, and
any *entry* reached directly — that is, by a jump or fall-through
rather than by a `CALLSUB` — from a *top-level entry*."  That is: some
path is in it with no call outstanding. -/
def TopLevel (code : Code) (e : Nat) : Prop :=
  ∃ s, Path code s ∧ s.entry = e ∧ s.returnStack = []

/-- `StackOffset code pc o`: some path reaches the instruction at `pc`
with *stack offset* `o`. -/
def StackOffset (code : Code) (pc : Nat) (o : Int) : Prop :=
  ∃ s, Path code s ∧ s.pc = pc ∧ pc < code.size ∧ s.stackOffset = o

/-- ***net stack effect***: "of an *entry*, the change in the depth of
the *data stack* from a `CALLSUB` to that *entry* to the `RETURNSUB`
that pops the return address it pushed."  `NetStackEffect code e v`:
some call to `e` returns with the change `v`. -/
def NetStackEffect (code : Code) (e : Nat) (v : Int) : Prop :=
  ∃ s f rest, Path code s ∧ opAt code s.pc = RETURNSUB
    ∧ s.returnStack = f :: rest ∧ f.callee = e
    ∧ v = (s.depth : Int) - (f.depth : Int)

/-- "along the *subroutine*'s *paths*".  `Within code s t`: control
passes from `s` to `t` while the *subroutine* that `s` is in has not
returned: the *return stack* never falls below where it stood at `s`. -/
inductive Within (code : Code) (s : State) : State → Prop
  | here : Within code s s
  | step {t u : State} : Within code s t → ControlFlow code t u →
      (∃ above, u.returnStack = above ++ s.returnStack) → Within code s u

/-- ***demand***: "of an *entry*, the deepest the *data stack* can
reach below its depth at the *entry*, along the *subroutine*'s
*paths*: the items that must already be on the stack when it is
entered."  `Demand code e d`: along them, some instruction reaches `d`
items below. -/
def Demand (code : Code) (e : Nat) (d : Int) : Prop :=
  ∃ s t, Path code s ∧ s.entry = e ∧ Within code s t ∧ t.pc < code.size
    ∧ d = (s.entryDepth : Int)
          - ((t.depth : Int) - ((infoAt code t.pc).pops : Int))

/-- **Constraint 1.**  "Every *reachable* *instruction* MUST be a valid
opcode." -/
def Constraint1 (code : Code) : Prop :=
  ∀ pc, Reachable code pc → (infoAt code pc).size ≠ 0

/-- **Constraint 2.**  "Every *reachable* `JUMP` and `JUMPI` MUST be
immediately preceded by a `PUSH`, whose immediate value is the
destination.  The destination MUST be a `JUMPDEST` or a `CALLDEST`
*instruction*." -/
def Constraint2 (code : Code) : Prop :=
  ∀ pc, Reachable code pc → (opAt code pc = JUMP ∨ opAt code pc = JUMPI) →
    ∃ dest, destination code pc = some dest ∧ dest < code.size
      ∧ Instruction code dest
      ∧ (opAt code dest = JUMPDEST ∨ opAt code dest = CALLDEST)

/-- **Constraint 3.**  "Every *reachable* `CALLSUB` MUST be immediately
preceded by a `PUSH`, whose immediate value is the destination.  The
destination MUST be a `CALLDEST` *instruction*." -/
def Constraint3 (code : Code) : Prop :=
  ∀ pc, Reachable code pc → opAt code pc = CALLSUB →
    ∃ dest, destination code pc = some dest ∧ dest < code.size
      ∧ Instruction code dest ∧ opAt code dest = CALLDEST

/-- **Constraint 4.**  "*Stack offsets* MUST be path-independent." -/
structure Constraint4 (code : Code) : Prop where
  /-- "every *path* reaching an *instruction* MUST arrive with the same
  *stack offset*" -/
  offset : ∀ pc o o', StackOffset code pc o → StackOffset code pc o' → o = o'
  /-- "every `CALLSUB` to a given *entry* MUST return with the same *net
  stack effect*" -/
  net : ∀ e v v', NetStackEffect code e v → NetStackEffect code e v' → v = v'
  /-- "every *reachable* *instruction* MUST belong to exactly one
  *subroutine*" -/
  one : ∀ pc e e', Subroutine code e pc → Subroutine code e' pc → e = e'

/-- **Constraint 5.**  Neither stack underflows. -/
structure Constraint5 (code : Code) (limit : Nat) : Prop where
  /-- "On every *path*: each *instruction* MUST find at least as many
  items on the *data stack* as it removes" -/
  items : ∀ s, Path code s → s.pc < code.size →
    (infoAt code s.pc).pops ≤ s.depth
  /-- "and each `RETURNSUB` MUST find a return address on the *return
  stack*." -/
  address : ∀ s, Path code s → opAt code s.pc = RETURNSUB →
    s.returnStack ≠ []
  /-- "An *entry*'s *demand* MUST NOT exceed 1024". -/
  demand : ∀ e d, Demand code e d → d ≤ (limit : Int)

/-- Code is ***valid***: there is at least one byte of it, and it meets
the five constraints. -/
structure Valid (code : Code) (limit : Nat) : Prop where
  nonempty : code.size ≠ 0
  c1 : Constraint1 code
  c2 : Constraint2 code
  c3 : Constraint3 code
  c4 : Constraint4 code
  c5 : Constraint5 code limit

end Ann
end EIP8337
