# The reference algorithm: Python beside Lean

[`validator.py`](../validator.py) is the reference.  [`EIP8337/Algorithm.lean`](EIP8337/Algorithm.lean) is the form
of it that the proofs are about.  This page sets the two side by side,
part by part, so that they can be checked against each other.  Both
excerpts are copied from the files by a script.

The Lean is the Python branch for branch, with these differences, none
of which changes what is accepted:

* **Tables.**  A Python dictionary or set is a Lean table: a function
  from a key to a value, and `put t k v` is `t` with `k` set to `v`.  A
  key that is absent in Python has a default in Lean: `none`, `0`, `[]`
  or `false`.
* **Loops.**  A Python `while` loop is a Lean function that calls
  itself.  Each has a budget of steps, `fuel`, and rejects the code if
  the budget runs out.  The proof shows that it never does on valid
  code.
* **Early exits.**  Python's `return False` is Lean's `none`.  Where a
  Lean function ends in `some s`, the Python carries on with the notes
  `s`.
* **Lists.**  The Python pushes and pops at the end of a list.  The
  Lean adds and takes at the head.  Where the Python appends several
  items, the Lean adds them reversed, so that they are taken in the
  same order.
* **The order of the demand checking.**  The Python queues the entries
  with a demand in the order it met them.  The Lean queues them in
  order of position.  The result does not depend on the order.

## Tables

Lean:

```lean
abbrev Table (α : Type) := Nat → α

def put {α : Type} (t : Table α) (k : Nat) (v : α) : Table α :=
  fun i => if i = k then v else t i
```

A table gives a value for every key.  `put t k v` gives `v` at `k` and
what `t` gave everywhere else.

## The scan for instructions

Python:

```python
instructions = set()
i = 0
while i < len(code):
    instructions.add(i)
    i += 1 + (code[i] - PUSH0 if PUSH0 < code[i] <= PUSH32 else 0)
```

Lean:

```lean
def scanList (code : Code) : Nat → Nat → List Nat
  | 0, _ => []
  | fuel + 1, i =>
    if i < code.size then i :: scanList code fuel (i + width (opAt code i))
    else []

def instructions (code : Code) : List Nat := scanList code code.size 0

def Instruction (code : Code) (pc : Nat) : Prop := pc ∈ instructions code
```

`width` is `1` plus the bytes of a `PUSH`'s immediate, as in the Python's last line.

## The notes

Python:

```python
visited = {}                  # pc -> (offset, entry) at first visit
required = {}                 # pc -> LABEL or ENTRY, set by jumps and calls
net_effect = {}               # entry -> its *net stack effect*, once known
inputs = defaultdict(int)     # entry -> its demand: the items it needs from its caller
# Two parent lists with different lifetimes.  parents is permanent
# and complete — every call and enter — for propagating demands in
# the demand checking.  enter_parents holds only arrivals whose entry's
# net is still unknown; each record is consumed exactly once, when
# that net is first set.
parents = defaultdict(list)   # child -> [(parent, offset)]
enter_parents = defaultdict(list)  # entry -> [(parent, offset)]
pending = defaultdict(list)   # entry -> return points waiting on its net
jump_children = defaultdict(list)  # entry -> entries it jumps or falls into
returning = set()             # entries that contain a RETURNSUB
work_items = [(0, 0, OUTER, None)]
```

Lean:

```lean
structure Item where
  pc : Nat
  offset : Int
  entry : Nat
  push : Option Nat

structure Notes where
  work : List Item
  visited : Table (Option (Int × Nat))
  required : Table Nat
  net : Table (Option Int)
  inputs : Table Nat
  parents : Table (List (Nat × Int))
  enterParents : Table (List (Nat × Int))
  pending : Table (List (Nat × Int × Nat))
  jumpChildren : Table (List Nat)
  returning : Table Bool
  topLevel : Table Bool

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
```

`required` holds `LABEL` and `ENTRY` in Python, `1` and `2` in Lean, and `0` for absent.
`net_effect` is `net`; `returning` and `top_level` are sets in Python and tables of `true`/`false` in Lean.

## Settling a net

Python:

```python
def resolve(entry, value):
    """Record an entry's net: release the return points waiting on
    it, and settle the entries that jump or fall into it, whose
    nets follow from this one.  False on a conflict."""
    settle = [(entry, value)]
    while settle:
        e, v = settle.pop()
        if e in net_effect:
            if net_effect[e] != v:
                return False  # Constraint 4: one net per entry
            continue
        net_effect[e] = v
        for ret_pc, offset, caller in pending.pop(e, ()):
            work_items.append((ret_pc, offset + v, caller, None))
        for parent, d in enter_parents[e]:
            settle.append((parent, d + v))
    return True
```

Lean:

```lean
def setNet (s : Notes) (e : Nat) (v : Int) : Notes :=
  let released : List Item := (s.pending e).map fun p =>
    { pc := p.1, offset := p.2.1 + v, entry := p.2.2, push := none }
  { s with net := put s.net e (some v),
           pending := put s.pending e [],
           work := released.reverse ++ s.work }

def settle (s : Notes) (e : Nat) (v : Int) : List (Nat × Int) :=
  ((s.enterParents e).map fun p => (p.1, p.2 + v)).reverse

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
```

`setNet` is the Python's `net_effect[e] = v` and its first `for` loop.  `settle` is its second.

## Taking an arrival off the list

Python:

```python
while work_items:
    pc, offset, entry, push = work_items.pop()
    if pc >= len(code):
        continue                     # implicit STOP: a valid end
    if pc not in instructions:
        return False                 # Constraints 2, 3: immediate data
    op = code[pc]
    size, pops, pushes, term = opcode_info(op)
    if size == 0:
        return False                 # Constraint 1: not a valid opcode
```

and, after the arrival at a `CALLDEST` shown next:

```python
if pc in visited:
    # Constraint 4: paths must agree.
    if visited[pc] != (offset, entry):
        return False
    continue
visited[pc] = (offset, entry)
```

Lean:

```lean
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
```

`run` is the `while`; `step` is one turn of it up to the first visit.  The Python's `continue` is the Lean's `some s`.

## Arriving at a `CALLDEST`

Python:

```python
# A CALLDEST is visited at offset 0, as its own entry; arriving
# any other way first records the link between the subroutines.
if op == CALLDEST and (entry != pc or offset != 0):
    parents[pc].append((entry, offset))
    jump_children[entry].append(pc)
    if pc in net_effect:      # settled: the arriving net follows
        if not resolve(entry, offset + net_effect[pc]):
            return False
    else:                     # each record is consumed exactly once
        enter_parents[pc].append((entry, offset))
    offset, entry = 0, pc
```

Lean:

```lean
def link (s : Notes) (pc : Nat) (offset : Int) (entry : Nat) : Notes :=
  { s with
    parents := put s.parents pc (s.parents pc ++ [(entry, offset)]),
    jumpChildren := put s.jumpChildren entry (s.jumpChildren entry ++ [pc]) }

def await (s : Notes) (pc : Nat) (offset : Int) (entry : Nat) : Notes :=
  { s with enterParents := put s.enterParents pc (s.enterParents pc ++ [(entry, offset)]) }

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
```

## The first visit

Python:

```python
# Constraints 2 and 3: a required destination type, if any.
if required.get(pc) == LABEL and op not in (JUMPDEST, CALLDEST):
    return False
if required.get(pc) == ENTRY and op != CALLDEST:
    return False

# Constraint 5: items used from below the subroutine's start.
need = pops - offset
if need > inputs[entry]:
    if need > stack_limit:
        return False
    inputs[entry] = need
offset += pushes - pops
nxt = pc + size
```

Lean:

```lean
def raise (limit : Nat) (s : Notes) (entry : Nat) (need : Int) : Option Notes :=
  if need > ((s.inputs entry : Nat) : Int) then
    if need > (limit : Int) then none
    else some { s with inputs := put s.inputs entry need.toNat }
  else some s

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
```

The Python has already written `visited[pc]`; the Lean's `visit` begins by writing it.
`after` is the Python's `offset` once `pushes - pops` is added.

## A `CALLSUB`

Python:

```python
if op == CALLSUB:
    if push is None:
        return False             # Constraint 3: PUSH before CALLSUB
    dest = push
    if dest >= len(code):
        return False
    if dest in visited and code[dest] != CALLDEST:
        return False
    required[dest] = ENTRY       # a jump's LABEL upgrades to ENTRY
    parents[dest].append((entry, offset))
    work_items.append((dest, 0, dest, None))
    if dest in net_effect:
        # Return point: call-site offset plus the callee's net.
        work_items.append((nxt, offset + net_effect[dest], entry, None))
    else:
        pending[dest].append((nxt, offset, entry))
```

Lean:

```lean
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
```

## A `RETURNSUB`

Python:

```python
elif op == RETURNSUB:
    returning.add(entry)
    if not resolve(entry, offset):
        return False
```

Lean:

```lean
      else if op = RETURNSUB then
        resolve fuel { s with returning := put s.returning entry true } [(entry, after)]
```

This is the branch of `visit` shown above.

## A `JUMP` or `JUMPI`

Python:

```python
elif op in (JUMP, JUMPI):
    if push is None:
        return False             # Constraint 2: PUSH before JUMP/JUMPI
    dest = push
    if dest >= len(code):
        return False
    if dest in visited and code[dest] not in (JUMPDEST, CALLDEST):
        return False
    required.setdefault(dest, LABEL)
    work_items.append((dest, offset, entry, None))
    if op == JUMPI:              # and the fall-through arm
        work_items.append((nxt, offset, entry, None))
```

Lean:

```lean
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
```

`required.setdefault(dest, LABEL)` sets `LABEL` only if nothing is set: the Lean's `if s.required dest = 0`.

## Falling through

Python:

```python
elif not term:                   # everything else falls through
    value = push_value(code, pc) if PUSH0 <= op <= PUSH32 else None
    work_items.append((nxt, offset, entry, value))
```

Lean:

```lean
def visitFall (code : Code) (s : Notes) (pc op nxt : Nat) (offset : Int) (entry : Nat) :
    Notes :=
  let value : Option Nat :=
    if PUSH0 ≤ op ∧ op ≤ PUSH32 then some (pushValue code pc) else none
  let next : Item := { pc := nxt, offset := offset, entry := entry, push := value }
  { s with work := next :: s.work }
```

## The top-level entries

Python:

```python
# Constraint 5, the return stack: the top level is a top-level entry,
# and so is every entry that a top-level entry jumps or falls into;
# no top-level entry may contain a RETURNSUB.  A worklist walks each
# jump link at most once — a CALLSUB makes no link, since its callee
# is entered with a return address.
top_level = {OUTER}
work = [OUTER]
while work:
    for e in jump_children[work.pop()]:
        if e not in top_level:
            top_level.add(e)
            work.append(e)
if top_level & returning:
    return False
```

Lean:

```lean
def topStep (acc : Table Bool × List Nat) (c : Nat) : Table Bool × List Nat :=
  if acc.1 c = true then acc else (put acc.1 c true, c :: acc.2)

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
```

The test `top_level & returning` is in `search`, below.

## The demand checking

Python:

```python
# The demand checking: a subroutine's demand for caller items, less the
# depth already on the stack at the entrance, becomes its parent's
# demand.  Demands only rise and the limit caps them, so this ends.
queue = deque(e for e in inputs if inputs[e])
queued = set(queue)
while queue:
    e = queue.popleft()
    queued.discard(e)
    for parent, d in parents[e]:
        need = inputs[e] - d
        if need > inputs[parent]:
            if need > stack_limit:
                return False
            inputs[parent] = need
            if parent not in queued:
                queue.append(parent)
                queued.add(parent)
```

Lean:

```lean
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
```

`demandStep` is the body of the Python's `for` loop.  `added` is what the Python appends to `queue`.

## The whole

Python:

```python
if len(code) == 0:
    return False

...

# Top-level code has no caller to take items from.
return inputs[OUTER] == 0
```

Lean:

```lean
def budget (code : Code) : Nat := 8 * (code.size + 2)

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

def validate (code : Code) (limit : Nat := 1024) : Bool :=
  (search code limit).isSome
```

`search` returns the notes where the Python returns `True`, and `none` where it returns `False`.
