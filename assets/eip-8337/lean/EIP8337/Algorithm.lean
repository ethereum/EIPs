import EIP8337.Basic

/-!
# The reference algorithm

`validator.py`, among EIP-8337's assets, in a form Lean can reason
about.  It is the same algorithm, branch for branch.  Two things
differ from the Python, and neither changes what it accepts.

* **Tables.**  The Python keeps its notes in dictionaries.  Here a
  table is a function from a key to a value, and `put` replaces one
  value.

* **Budgets.**  Lean accepts a loop only when it can see that the loop
  ends.  Each loop here counts its steps down from a budget and
  rejects the code if the budget runs out.  `Complete.lean` proves that no budget
  runs out on valid code.

Everything is in the namespace `Ref`.
-/

namespace EIP8337

/-- A table: a value for every key. -/
abbrev Table (α : Type) := Nat → α

/-- The table `t`, with the value at `k` replaced by `v`. -/
def put {α : Type} (t : Table α) (k : Nat) (v : α) : Table α :=
  fun i => if i = k then v else t i

namespace Ref

/-- An arrival waiting to be visited: the position; the *stack offset*
on arrival; the *entry* it was reached from; and the value of the
`PUSH` immediately before, if the arrival is by falling through one. -/
structure Item where
  pc : Nat
  offset : Int
  entry : Nat
  push : Option Nat

/-- The notes the traversal keeps.  An *entry* is the position of a
`CALLDEST`, or of the first instruction: position 0 is the entry of
top-level code (`OUTER` in the Python). -/
structure Notes where
  /-- The arrivals waiting.  The next to be visited is the head. -/
  work : List Item
  /-- The *stack offset* and *entry* of an instruction at its first visit. -/
  visited : Table (Option (Int × Nat))
  /-- 0: nothing asked; 1: must be a `JUMPDEST` or `CALLDEST`; 2: a `CALLDEST`. -/
  required : Table Nat
  /-- An entry's *net stack effect*, once known. -/
  net : Table (Option Int)
  /-- An entry's *demand*. -/
  inputs : Table Nat
  /-- Every call and every entrance: `child ↦ (parent, offset)`. -/
  parents : Table (List (Nat × Int))
  /-- Entrances waiting for the entered entry's net. -/
  enterParents : Table (List (Nat × Int))
  /-- Return points waiting on a callee's net: `(pc, offset, caller)`. -/
  pending : Table (List (Nat × Int × Nat))
  /-- The entries an entry jumps or falls into. -/
  jumpChildren : Table (List Nat)
  /-- Entries that contain a `RETURNSUB`. -/
  returning : Table Bool
  /-- Entries reached from the top level by jumps and falls alone. -/
  topLevel : Table Bool

/-- The notes before the traversal: one arrival, at the first
instruction, at offset 0, in top-level code. -/
def Notes.init : Notes :=
  { work := [{ pc := 0, offset := 0, entry := 0, push := none }]
    visited := fun _ => none
    required := fun _ => 0
    net := fun _ => none
    inputs := fun _ => 0
    parents := fun _ => []
    enterParents := fun _ => []
    pending := fun _ => []
    jumpChildren := fun _ => []
    returning := fun _ => false
    topLevel := fun _ => false }

/-- Record the net `v` of entry `e`, and release the return points
that were waiting on it: each becomes an arrival, at the offset the
return brings. -/
def setNet (s : Notes) (e : Nat) (v : Int) : Notes :=
  let released : List Item := (s.pending e).map fun p =>
    { pc := p.1, offset := p.2.1 + v, entry := p.2.2, push := none }
  { s with net := put s.net e (some v),
           pending := put s.pending e [],
           work := released.reverse ++ s.work }

/-- The nets that follow from the net `v` of entry `e`: an entry that
jumps or falls into `e` at offset `d` returns with `d + v`. -/
def settle (s : Notes) (e : Nat) (v : Int) : List (Nat × Int) :=
  ((s.enterParents e).map fun p => (p.1, p.2 + v)).reverse

/-- Record an entry's net, and the nets that follow from it.  `none`
on a conflict.  The list is the Python's `settle`, its top at the head. -/
def resolve (fuel : Nat) (s : Notes) (todo : List (Nat × Int)) : Option Notes :=
  match todo with
  | [] => some s
  | (e, v) :: rest =>
    match fuel with
    | 0 => none
    | fuel + 1 =>
      match s.net e with
      | some w => if w = v then resolve fuel s rest else none   -- Constraint 4
      | none => resolve fuel (setNet s e v) (settle s e v ++ rest)

/-- Record that control passes from the subroutine of `entry` into the
one that begins at the `CALLDEST` `pc`, at offset `offset`, by a jump
or by falling. -/
def link (s : Notes) (pc : Nat) (offset : Int) (entry : Nat) : Notes :=
  { s with
    parents := put s.parents pc (s.parents pc ++ [(entry, offset)]),
    jumpChildren := put s.jumpChildren entry (s.jumpChildren entry ++ [pc]) }

/-- Record that the entry `entry`, which enters the `CALLDEST` `pc` at
offset `offset`, is waiting for the net of the subroutine there. -/
def await (s : Notes) (pc : Nat) (offset : Int) (entry : Nat) : Notes :=
  { s with enterParents := put s.enterParents pc (s.enterParents pc ++ [(entry, offset)]) }

/-- Arrive at the instruction at `pc`, whose opcode is `op`.  A
`CALLDEST` is visited at offset 0, as its own entry; arriving any other
way first records the link between the subroutines.  The result is the
notes, and the offset and entry to visit with. -/
def enter (fuel : Nat) (s : Notes) (pc : Nat) (offset : Int) (entry op : Nat) :
    Option (Notes × Int × Nat) :=
  if op = CALLDEST ∧ (entry ≠ pc ∨ offset ≠ 0) then
    let s := link s pc offset entry
    match s.net pc with
    | some v =>
      match resolve fuel s [(entry, offset + v)] with
      | none => none
      | some s => some (s, 0, pc)
    | none => some (await s pc offset entry, 0, pc)
  else some (s, offset, entry)

/-- Constraint 5 at one instruction: the items it uses from below the
subroutine's start are `need`.  Raise the entry's demand to that, or
reject the code if it is over the limit. -/
def raise (limit : Nat) (s : Notes) (entry : Nat) (need : Int) : Option Notes :=
  if need > ((s.inputs entry : Nat) : Int) then
    if need > (limit : Int) then none
    else some { s with inputs := put s.inputs entry need.toNat }
  else some s

/-- A `CALLSUB`, with `offset` the stack offset it leaves and `nxt` the
instruction after it. -/
def visitCall (code : Code) (s : Notes) (nxt : Nat) (offset : Int) (entry : Nat)
    (push : Option Nat) : Option Notes :=
  match push with
  | none => none                                                -- Constraint 3
  | some dest =>
    if dest ≥ code.size then none
    else if (s.visited dest).isSome ∧ opAt code dest ≠ CALLDEST then none
    else
      let callee : Item := { pc := dest, offset := 0, entry := dest, push := none }
      let s := { s with
        required := put s.required dest 2,
        parents := put s.parents dest (s.parents dest ++ [(entry, offset)]),
        work := callee :: s.work }
      match s.net dest with
      | some v =>
        let back : Item := { pc := nxt, offset := offset + v, entry := entry, push := none }
        some { s with work := back :: s.work }
      | none =>
        let waiting := s.pending dest ++ [(nxt, offset, entry)]
        some { s with pending := put s.pending dest waiting }

/-- A `JUMP` or a `JUMPI`. -/
def visitJump (code : Code) (s : Notes) (op nxt : Nat) (offset : Int) (entry : Nat)
    (push : Option Nat) : Option Notes :=
  match push with
  | none => none                                                -- Constraint 2
  | some dest =>
    if dest ≥ code.size then none
    else if (s.visited dest).isSome
        ∧ opAt code dest ≠ JUMPDEST ∧ opAt code dest ≠ CALLDEST then none
    else
      let target : Item := { pc := dest, offset := offset, entry := entry, push := none }
      let next : Item := { pc := nxt, offset := offset, entry := entry, push := none }
      let s := { s with
        required := if s.required dest = 0 then put s.required dest 1 else s.required,
        work := target :: s.work }
      if op = JUMPI then some { s with work := next :: s.work } else some s

/-- An instruction that falls through to the next. -/
def visitFall (code : Code) (s : Notes) (pc op nxt : Nat) (offset : Int) (entry : Nat) :
    Notes :=
  let value : Option Nat :=
    if PUSH0 ≤ op ∧ op ≤ PUSH32 then some (pushValue code pc) else none
  let next : Item := { pc := nxt, offset := offset, entry := entry, push := value }
  { s with work := next :: s.work }

/-- The first visit to the instruction at `pc`. -/
def visit (code : Code) (limit fuel : Nat) (s : Notes) (pc : Nat) (offset : Int)
    (entry : Nat) (push : Option Nat) : Option Notes :=
  let op := opAt code pc
  let info := opcodeInfo op
  let s := { s with visited := put s.visited pc (some (offset, entry)) }
  if s.required pc = 1 ∧ op ≠ JUMPDEST ∧ op ≠ CALLDEST then none   -- Constraint 2
  else if s.required pc = 2 ∧ op ≠ CALLDEST then none              -- Constraint 3
  else
    match raise limit s entry ((info.pops : Int) - offset) with
    | none => none                                                 -- Constraint 5
    | some s =>
      let after := offset + (info.pushes : Int) - (info.pops : Int)
      let nxt := pc + info.size
      if op = CALLSUB then visitCall code s nxt after entry push
      else if op = RETURNSUB then
        resolve fuel { s with returning := put s.returning entry true } [(entry, after)]
      else if op = JUMP ∨ op = JUMPI then visitJump code s op nxt after entry push
      else if info.term = false then some (visitFall code s pc op nxt after entry)
      else some s

/-- Take one arrival off the list and deal with it. -/
def step (code : Code) (limit fuel : Nat) (s : Notes) (item : Item) : Option Notes :=
  if item.pc ≥ code.size then some s                            -- implicit STOP
  else if ¬ Instruction code item.pc then none                  -- immediate data
  else
    let op := opAt code item.pc
    if (opcodeInfo op).size = 0 then none else                  -- Constraint 1
    match enter fuel s item.pc item.offset item.entry op with
    | none => none
    | some (s, offset, entry) =>
      match s.visited item.pc with
      | some (o, e) =>                                          -- Constraint 4
        if o = offset ∧ e = entry then some s else none
      | none => visit code limit fuel s item.pc offset entry item.push

/-- The traversal: the Python's `while work_items`. -/
def run (code : Code) (limit budget : Nat) (fuel : Nat) (s : Notes) : Option Notes :=
  match s.work with
  | [] => some s
  | item :: work =>
    match fuel with
    | 0 => none
    | fuel + 1 =>
      match step code limit budget { s with work := work } item with
      | none => none
      | some s => run code limit budget fuel s

/-- Mark the entry `c` as top-level, and list it, unless it is marked. -/
def topStep (acc : Table Bool × List Nat) (c : Nat) : Table Bool × List Nat :=
  if acc.1 c = true then acc else (put acc.1 c true, c :: acc.2)

/-- The entries reached from the top level by jumps and falls alone. -/
def topLevels (s : Notes) (fuel : Nat) (todo : List Nat) (top : Table Bool) :
    Option (Table Bool) :=
  match todo with
  | [] => some top
  | e :: rest =>
    match fuel with
    | 0 => none
    | fuel + 1 =>
      let acc := (s.jumpChildren e).foldl topStep (top, rest)
      topLevels s fuel acc.2 acc.1

/-- One parent of `e`, in the demand checking: what `e` demands, less
the depth already on the stack at the entrance, the parent must demand. -/
def demandStep (limit e : Nat) (acc : Option (Notes × List Nat × Table Bool))
    (p : Nat × Int) : Option (Notes × List Nat × Table Bool) :=
  match acc with
  | none => none
  | some (s, added, queued) =>
    let need : Int := ((s.inputs e : Nat) : Int) - p.2
    let have_ : Int := ((s.inputs p.1 : Nat) : Int)
    if need > have_ then
      if need > (limit : Int) then none                         -- Constraint 5
      else
        let s := { s with inputs := put s.inputs p.1 need.toNat }
        if queued p.1 = true then some (s, added, queued)
        else some (s, added ++ [p.1], put queued p.1 true)
    else some (s, added, queued)

/-- The demand checking.  The queue's front is the head. -/
def demands (limit : Nat) (fuel : Nat) (s : Notes) (queue : List Nat)
    (queued : Table Bool) : Option Notes :=
  match queue with
  | [] => some s
  | e :: rest =>
    match fuel with
    | 0 => none
    | fuel + 1 =>
      match (s.parents e).foldl (demandStep limit e) (some (s, [], put queued e false)) with
      | none => none
      | some (s, added, queued) => demands limit fuel s (rest ++ added) queued

/-- The step budget of the traversal, and of each settling of a net. -/
def budget (code : Code) : Nat := 8 * (code.size + 2)

/-- The reference validator: what it learned of the code, or `none` if
it rejects the code. -/
def search (code : Code) (limit : Nat := 1024) : Option Notes :=
  if code.size = 0 then none else
  let n := code.size
  match run code limit (budget code) (budget code) Notes.init with
  | none => none
  | some s =>
    -- Constraint 5, the return stack: no top-level entry may contain
    -- a RETURNSUB.
    match topLevels s (n + 2) [0] (put (fun _ => false) 0 true) with
    | none => none
    | some top =>
      let s := { s with topLevel := top }
      if (List.range n).any (fun e => top e && s.returning e) then none
      else
        let queue := (List.range n).filter (fun e => s.inputs e ≠ 0)
        let queued : Table Bool := queue.foldl (fun q e => put q e true) (fun _ => false)
        match demands limit ((n + 2) * (limit + 2)) s queue queued with
        | none => none
        | some s =>
          -- Top-level code has no caller to take items from.
          if s.inputs 0 = 0 then some s else none

/-- Whether the reference validator accepts the code. -/
def validate (code : Code) (limit : Nat := 1024) : Bool :=
  (search code limit).isSome

end Ref

end EIP8337
