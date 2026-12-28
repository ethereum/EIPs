import EIP8337.Basic

/-!
# What `valid` means

EIP-8337's definitions and its five constraints.  Each definition has
the name the EIP gives the term and stands under the EIP's words for
it, quoted.

The constraints are read over every *path*: every sequence of
*instructions* that control could follow, both arms of every `JUMPI`,
without regard to data.  So what a path can do next depends on three
things only: where it is in the code, how deep the *data stack* is,
and what return addresses are on the *return stack*.
-/

namespace EIP8337

/-- Where a *path* stands. -/
structure State where
  /-- ***PC***: "the position in the code, the index of the next
  *instruction* to execute". -/
  pc : Nat
  /-- The depth of the ***data stack***: "the number of items on it". -/
  depth : Nat
  /-- The ***return stack***: "the stack of return addresses, pushed
  only by `CALLSUB`, popped only by `RETURNSUB`".  The latest is first. -/
  returnStack : List Nat

/-- ***control flow***: "the possible transfers of control: which
*instruction* may execute after which — the next in sequence, or a
jump's or call's destination."  `ControlFlow code s t`: from `s`,
control may pass to `t`. -/
inductive ControlFlow (code : Code) : State → State → Prop
  /-- An instruction that does not end its block passes control to the
  next in sequence.  `JUMPI` is one: this is the arm not taken. -/
  | next {s : State} :
      s.pc < code.size → (infoAt code s.pc).term = false →
      ControlFlow code s
        { pc := s.pc + (infoAt code s.pc).size
          depth := s.depth - (infoAt code s.pc).pops + (infoAt code s.pc).pushes
          returnStack := s.returnStack }
  /-- A `JUMP`, or a `JUMPI` taken, passes control to its destination. -/
  | jump {s : State} {dest : Nat} :
      (opAt code s.pc = JUMP ∨ opAt code s.pc = JUMPI) →
      destination code s.pc = some dest →
      ControlFlow code s
        { pc := dest, depth := s.depth - (infoAt code s.pc).pops
          returnStack := s.returnStack }
  /-- A `CALLSUB` pushes its return address and passes control to its
  destination. -/
  | call {s : State} {dest : Nat} :
      opAt code s.pc = CALLSUB → destination code s.pc = some dest →
      ControlFlow code s
        { pc := dest, depth := s.depth - 1, returnStack := (s.pc + 1) :: s.returnStack }
  /-- A `RETURNSUB` pops a return address and passes control to it. -/
  | ret {s : State} {address : Nat} {rest : List Nat} :
      opAt code s.pc = RETURNSUB → s.returnStack = address :: rest →
      ControlFlow code s { pc := address, depth := s.depth, returnStack := rest }

/-- Where *execution* begins: "at the first *instruction* after the
*header*", both stacks empty. -/
def start : State := { pc := 0, depth := 0, returnStack := [] }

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

/-- A path enters at the *entry* `e`: it is where *execution* begins,
or it has arrived at the `CALLDEST` `e`.  "Control may arrive at a
`CALLDEST` by a call, by a jump, or by falling through." -/
def Enters (code : Code) (e : Nat) (a : State) : Prop :=
  Path code a ∧ a.pc = e ∧ (a = start ∨ opAt code e = CALLDEST)

/-- Control passes from `a` to `t`, and what was entered at `a` has not
returned: the *return stack* has not fallen below where it stood at
`a`. -/
inductive Within (code : Code) (a : State) : State → Prop
  | here : Within code a a
  | step {t u : State} : Within code a t → ControlFlow code t u →
      (∃ above, u.returnStack = above ++ a.returnStack) → Within code a u

/-- The call that arrived at `c` returns at `r`: a `RETURNSUB` there
"pops the return address that `CALLSUB` pushed". -/
def Returns (code : Code) (c r : State) : Prop :=
  Within code c r ∧ opAt code r.pc = RETURNSUB ∧ r.returnStack = c.returnStack

/-- From `a`, control reaches `t` "without passing through a
`CALLDEST` on the way, a `CALLSUB` that returns counting as a step to
the *instruction* after it." -/
inductive Stays (code : Code) (a : State) : State → Prop
  | here : Stays code a a
  /-- A transfer that neither calls nor returns, and does not arrive at
  a `CALLDEST`. -/
  | step {t u : State} : Stays code a t → ControlFlow code t u →
      u.returnStack = t.returnStack → opAt code u.pc ≠ CALLDEST → Stays code a u
  /-- A `CALLSUB` that returns, counted as a step to the instruction
  after it, if that is not a `CALLDEST`. -/
  | over {t c r u : State} : Stays code a t → opAt code t.pc = CALLSUB →
      ControlFlow code t c → Returns code c r → ControlFlow code r u →
      opAt code u.pc ≠ CALLDEST → Stays code a u

/-- ***subroutine***: "the code an *entry* owns: everything *reachable*
from it without passing through a `CALLDEST` on the way, a `CALLSUB`
that returns counting as a step to the *instruction* after it."
`Subroutine code e pc`: the instruction at `pc` is in the subroutine of
the entry `e`. -/
def Subroutine (code : Code) (e pc : Nat) : Prop :=
  ∃ a t, Enters code e a ∧ Stays code a t ∧ t.pc = pc ∧ pc < code.size

/-- ***stack offset***: "of an *instruction*, the depth of the *data
stack* there, minus its depth at the *entry* of its *subroutine*."
`StackOffset code pc o`: a path reaches the instruction at `pc` with
stack offset `o`. -/
def StackOffset (code : Code) (pc : Nat) (o : Int) : Prop :=
  ∃ e a t, Enters code e a ∧ Stays code a t ∧ t.pc = pc ∧ pc < code.size
    ∧ o = (t.depth : Int) - (a.depth : Int)

/-- ***net stack effect***: "of an *entry*, the change in the depth of
the *data stack* from arriving at that *entry* by a `CALLSUB` to the
`RETURNSUB` that pops the return address that `CALLSUB` pushed."
`NetStackEffect code e v`: a `CALLSUB` to `e` returns with the change
`v`. -/
def NetStackEffect (code : Code) (e : Nat) (v : Int) : Prop :=
  ∃ t c r, Path code t ∧ opAt code t.pc = CALLSUB ∧ ControlFlow code t c ∧ c.pc = e
    ∧ Returns code c r ∧ v = (r.depth : Int) - (c.depth : Int)

/-- ***demand***: "of an *entry*, the deepest the *data stack* can
reach below its depth at the *entry*, along the *subroutine*'s *paths*:
the items that must already be on the stack when it is entered."
`Reaches code e d`: along them, an instruction reaches `d` items below
the depth at the entry.  The demand is the greatest such `d`. -/
def Reaches (code : Code) (e : Nat) (d : Int) : Prop :=
  ∃ a t, Enters code e a ∧ Within code a t ∧ t.pc < code.size
    ∧ d = (a.depth : Int) - ((t.depth : Int) - ((infoAt code t.pc).pops : Int))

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
  demand : ∀ e d, Reaches code e d → d ≤ (limit : Int)

/-- Code is ***valid***: there is at least one byte of it, and it meets
the five constraints. -/
structure Valid (code : Code) (limit : Nat) : Prop where
  nonempty : code.size ≠ 0
  c1 : Constraint1 code
  c2 : Constraint2 code
  c3 : Constraint3 code
  c4 : Constraint4 code
  c5 : Constraint5 code limit

end EIP8337
