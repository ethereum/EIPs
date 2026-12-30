# The constraints of EIP-8337, in Lean

The formal statement is [`EIP8337/Spec.lean`](EIP8337/Spec.lean).  This page sets each part
of it beside the EIP's words and reads the Lean aloud.  The Lean here
is copied from that file.

## How to read the symbols

| Lean | Read as |
|---|---|
| `∀ x,` | for every `x` |
| `∃ x,` | there is an `x` such that |
| `A → B` | if `A` then `B` |
| `∧`, `∨` | and, or |
| `x :: xs` | the list `xs` with `x` put first |
| `[]`, `a ++ b` | the empty list; `a` followed by `b` |
| `code.size` | the length of the code |
| `opAt code pc` | the opcode at position `pc` |
| `infoAt code pc` | what the opcode there removes from the stack, adds to it, its size, and whether it ends its block |
| `some dest` | "there is one, and it is `dest`" |

## A path

> ***path***: a possible sequence of executed *instructions*, starting at
> the first *instruction*; validation follows both arms of every `JUMPI`,
> without regard to data values.

A path does not depend on data, so where it stands is three things:

```lean
structure State where
  pc : Nat
  depth : Nat
  returnStack : List Nat
```

The position, the depth of the *data stack*, and the *return stack*,
latest address first.  *Control flow* is the four ways to go on:

```lean
inductive ControlFlow (code : Code) : State → State → Prop
  | next {s : State} :
      s.pc < code.size → (infoAt code s.pc).term = false →
      ControlFlow code s
        { pc := s.pc + (infoAt code s.pc).size
          depth := s.depth - (infoAt code s.pc).pops + (infoAt code s.pc).pushes
          returnStack := s.returnStack }
  | jump {s : State} {dest : Nat} :
      (opAt code s.pc = JUMP ∨ opAt code s.pc = JUMPI) →
      destination code s.pc = some dest →
      ControlFlow code s
        { pc := dest, depth := s.depth - (infoAt code s.pc).pops
          returnStack := s.returnStack }
  | call {s : State} {dest : Nat} :
      opAt code s.pc = CALLSUB → destination code s.pc = some dest →
      ControlFlow code s
        { pc := dest, depth := s.depth - 1, returnStack := (s.pc + 1) :: s.returnStack }
  | ret {s : State} {address : Nat} {rest : List Nat} :
      opAt code s.pc = RETURNSUB → s.returnStack = address :: rest →
      ControlFlow code s { pc := address, depth := s.depth, returnStack := rest }
```

* `next`: an instruction that does not end its block passes control to
  the next, the depth changed by what it removes and adds.
* `jump`: a `JUMP` or `JUMPI` passes control to its destination.
* `call`: a `CALLSUB` puts its return address on the return stack and
  passes control to its destination.
* `ret`: a `RETURNSUB` takes a return address off and passes control to it.

```lean
def start : State := { pc := 0, depth := 0, returnStack := [] }
```

```lean
inductive Path (code : Code) : State → Prop
  | first : Path code start
  | step {s t : State} : Path code s → ControlFlow code s t → Path code t
```

A path begins where execution begins, with both stacks empty, and goes
on by control flow.  `Path code s` says that some path leads to `s`.

## The terms

> ***reachable***: on some *path*.

```lean
def Reachable (code : Code) (pc : Nat) : Prop :=
  ∃ s, Path code s ∧ s.pc = pc ∧ pc < code.size
```

> ***entry***: a `CALLDEST`, or the first *instruction* after the *header*,
> where *execution* begins.  Control may arrive at a `CALLDEST` by a call,
> by a jump, or by falling through.

```lean
def Entry (code : Code) (e : Nat) : Prop :=
  Reachable code e ∧ (e = 0 ∨ opAt code e = CALLDEST)
```

```lean
def Enters (code : Code) (e : Nat) (a : State) : Prop :=
  Path code a ∧ a.pc = e ∧ (a = start ∨ opAt code e = CALLDEST)
```

`Enters code e a`: the path that leads to `a` has just entered at the
entry `e`.  Either `a` is where execution begins, or `e` is a `CALLDEST`
and the path is there.

> ***subroutine***: the code an *entry* owns: everything *reachable* from it
> without passing through a `CALLDEST` on the way, a `CALLSUB` that returns
> counting as a step to the *instruction* after it.

```lean
inductive Within (code : Code) (a : State) : State → Prop
  | here : Within code a a
  | step {t u : State} : Within code a t → ControlFlow code t u →
      (∃ above, u.returnStack = above ++ a.returnStack) → Within code a u
```

```lean
def Returns (code : Code) (c r : State) : Prop :=
  Within code c r ∧ opAt code r.pc = RETURNSUB ∧ r.returnStack = c.returnStack
```

```lean
inductive Stays (code : Code) (a : State) : State → Prop
  | here : Stays code a a
  | step {t u : State} : Stays code a t → ControlFlow code t u →
      u.returnStack = t.returnStack → opAt code u.pc ≠ CALLDEST → Stays code a u
  | over {t c r u : State} : Stays code a t → opAt code t.pc = CALLSUB →
      ControlFlow code t c → Returns code c r → ControlFlow code r u →
      opAt code u.pc ≠ CALLDEST → Stays code a u
```

```lean
def Subroutine (code : Code) (e pc : Nat) : Prop :=
  ∃ a t, Enters code e a ∧ Stays code a t ∧ t.pc = pc ∧ pc < code.size
```

* `Within code a t`: the path goes on from `a` to `t`, and the return
  stack never falls below where it stood at `a`: what was entered at
  `a` has not returned.
* `Returns code c r`: a call arrived at `c`, and at `r` a `RETURNSUB`
  finds the return stack as it was at `c`: it pops the address that
  call pushed.
* `Stays code a t`: the EIP's sentence.  From `a` the path reaches `t`
  by steps that neither call nor return and do not arrive at a
  `CALLDEST` (`step`), a call that returns counting as one step
  (`over`).
* `Subroutine code e pc`: some path enters at `e` and, staying, reaches
  the instruction at `pc`.

> ***stack offset***: of an *instruction*, the depth of the *data stack*
> there, minus its depth at the *entry* of its *subroutine*.

```lean
def StackOffset (code : Code) (pc : Nat) (o : Int) : Prop :=
  ∃ e a t, Enters code e a ∧ Stays code a t ∧ t.pc = pc ∧ pc < code.size
    ∧ o = (t.depth : Int) - (a.depth : Int)
```

Some path enters at an entry, stays, and reaches `pc`; `o` is the depth
there less the depth where it entered.

> ***net stack effect***: of an *entry*, the change in the depth of the
> *data stack* from arriving at that *entry* by a `CALLSUB` to the
> `RETURNSUB` that pops the return address that `CALLSUB` pushed.

```lean
def NetStackEffect (code : Code) (e : Nat) (v : Int) : Prop :=
  ∃ t c r, Path code t ∧ opAt code t.pc = CALLSUB ∧ ControlFlow code t c ∧ c.pc = e
    ∧ Returns code c r ∧ v = (r.depth : Int) - (c.depth : Int)
```

A path is at a `CALLSUB`, the call arrives at `e`, and it returns; `v`
is the depth at the return less the depth on arriving.

> ***demand***: of an *entry*, the deepest the *data stack* can reach below
> its depth at the *entry*, along the *subroutine*'s *paths*: the items that
> must already be on the stack when it is entered.

```lean
def Reaches (code : Code) (e : Nat) (d : Int) : Prop :=
  ∃ a t, Enters code e a ∧ Within code a t ∧ t.pc < code.size
    ∧ d = (a.depth : Int) - ((t.depth : Int) - ((infoAt code t.pc).pops : Int))
```

A path enters at `e` and goes on, not yet returned, to an instruction
that reaches `d` items below the depth at the entry.  The demand is the
greatest such `d`.

## Constraint 1

> Every *reachable* *instruction* MUST be a valid opcode.

```lean
def Constraint1 (code : Code) : Prop :=
  ∀ pc, Reachable code pc → (infoAt code pc).size ≠ 0
```

For every reachable `pc`, the opcode there is in the table of valid
opcodes.  (The table gives an opcode that is not valid a size of zero.)

## Constraint 2

> Every *reachable* `JUMP` and `JUMPI` MUST be immediately preceded by a
> `PUSH`, whose immediate value is the destination.  The destination MUST
> be a `JUMPDEST` or a `CALLDEST` *instruction*.

```lean
def Constraint2 (code : Code) : Prop :=
  ∀ pc, Reachable code pc → (opAt code pc = JUMP ∨ opAt code pc = JUMPI) →
    ∃ dest, destination code pc = some dest ∧ dest < code.size
      ∧ Instruction code dest
      ∧ (opAt code dest = JUMPDEST ∨ opAt code dest = CALLDEST)
```

`destination code pc` is the value pushed by the `PUSH` immediately
before `pc`, if there is one.

## Constraint 3

> Every *reachable* `CALLSUB` MUST be immediately preceded by a `PUSH`,
> whose immediate value is the destination.  The destination MUST be a
> `CALLDEST` *instruction*.

```lean
def Constraint3 (code : Code) : Prop :=
  ∀ pc, Reachable code pc → opAt code pc = CALLSUB →
    ∃ dest, destination code pc = some dest ∧ dest < code.size
      ∧ Instruction code dest ∧ opAt code dest = CALLDEST
```

## Constraint 4

> *Stack offsets* MUST be path-independent:
>
> * every *path* reaching an *instruction* MUST arrive with the same
>   *stack offset*;
> * every `CALLSUB` to a given *entry* MUST return with the same *net
>   stack effect*; and
> * every *reachable* *instruction* MUST belong to exactly one
>   *subroutine*.

```lean
structure Constraint4 (code : Code) : Prop where
  offset : ∀ pc o o', StackOffset code pc o → StackOffset code pc o' → o = o'
  net : ∀ e v v', NetStackEffect code e v → NetStackEffect code e v' → v = v'
  one : ∀ pc e e', Subroutine code e pc → Subroutine code e' pc → e = e'
```

Each clause says: whatever two paths give, they give the same.

## Constraint 5

> On every *path*: each *instruction* MUST find at least as many items on
> the *data stack* as it removes, and each `RETURNSUB` MUST find a return
> address on the *return stack*.  An *entry*'s *demand* MUST NOT exceed
> 1024.

```lean
structure Constraint5 (code : Code) (limit : Nat) : Prop where
  items : ∀ s, Path code s → s.pc < code.size →
    (infoAt code s.pc).pops ≤ s.depth
  address : ∀ s, Path code s → opAt code s.pc = RETURNSUB →
    s.returnStack ≠ []
  demand : ∀ e d, Reaches code e d → d ≤ (limit : Int)
```

The demand does not exceed the limit exactly when nothing the
subroutine reaches does.  The limit is 1024.

## Valid

```lean
structure Valid (code : Code) (limit : Nat) : Prop where
  nonempty : code.size ≠ 0
  c1 : Constraint1 code
  c2 : Constraint2 code
  c3 : Constraint3 code
  c4 : Constraint4 code
  c5 : Constraint5 code limit
```

## What is proven

With `Ref.validate` the reference algorithm ([`EIP8337/Algorithm.lean`](EIP8337/Algorithm.lean)):

```lean
theorem sound        : Ref.validate code limit = true → Valid code limit
theorem complete     : Valid code limit → Ref.validate code limit = true
theorem validate_iff : Ref.validate code limit = true ↔ Valid code limit
```

If the algorithm accepts the code, the code is valid.  If the code is
valid, the algorithm accepts it.  The three are in [`EIP8337/Main.lean`](EIP8337/Main.lean),
and Lean reports that each rests on its three standard axioms and
nothing else.

## What is left to trust

Lean checks every step of the proofs.  What is left to trust is:

* **Lean itself.**  Its checker is small and widely relied on.
* **That the definitions above say what the EIP's English says.**
  They are written to be read beside it, as on this page.
* **That the algorithm in Lean is the algorithm in [`validator.py`](../validator.py).**
  It is a transcription, tested to give the same verdict on the shared
  vectors and on twenty thousand random programs.
* **That every execution of the EVM follows a path.**  An execution
  takes one arm of each `JUMPI`, and each instruction changes the depth
  as the opcode table says, so it is one of the paths above.  There is
  no EVM in these files for that to be proven of.

The proofs say nothing of EIP-8024's immediates: the opcode table is
Prague's, with EIP-7979's three instructions.
