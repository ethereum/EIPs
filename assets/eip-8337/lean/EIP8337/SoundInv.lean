import EIP8337.RecordValid
import EIP8337.Scan
import EIP8337.Algorithm

/-!
# The reference algorithm is sound

If the algorithm accepts a code, the notes it ends with are a good
record of the code (`Record.lean`), and so the code is valid
(`RecordValid.lean`).

The proof is an invariant of the traversal: every instruction visited
so far agrees with the instructions control passes to from it, or the
arrival that will make it agree is still waiting to be dealt with.

Nothing in this file states the EIP or the algorithm.  It is machinery
of the proof.
-/

namespace EIP8337
open Ann
namespace Ref

theorem put_same {α : Type} (t : Table α) (k : Nat) (v : α) : put t k v k = v := by
  simp [put]

theorem put_other {α : Type} (t : Table α) (v : α) {k i : Nat} (h : i ≠ k) :
    put t k v i = t i := by
  simp [put, h]

/-- Nets that `resolve` has still to record. -/
abbrev Todo := List (Nat × Int)

/-- An arrival at `j`, at offset `o`, from entry `e`, is waiting: on
the list, or in hand (`X`). -/
def Owed (s : Notes) (X : List Item) (j : Nat) (o : Int) (e : Nat) : Prop :=
  ∃ it, it ∈ X ++ s.work ∧ it.pc = j ∧ it.offset = o ∧ it.entry = e

/-- The net of `e` is what entering `j` at offset `d` makes it, or will be. -/
def NetLink (s : Notes) (T : Todo) (e j : Nat) (d : Int) : Prop :=
  match s.net j with
  | some v => s.net e = some (d + v) ∨ (e, d + v) ∈ T
  | none => (e, d) ∈ s.enterParents j

/-- The link from `e` into the `CALLDEST` `j` at offset `d` is recorded. -/
def LinkRec (s : Notes) (T : Todo) (e j : Nat) (d : Int) : Prop :=
  (e = j ∧ d = 0)
  ∨ ((e, d) ∈ s.parents j ∧ j ∈ s.jumpChildren e ∧ NetLink s T e j d)

/-- The arrival at `j`, at offset `o`, from entry `e`, has been dealt with. -/
def Est (code : Code) (s : Notes) (T : Todo) (j : Nat) (o : Int) (e : Nat) : Prop :=
  code.size ≤ j
  ∨ (opAt code j ≠ CALLDEST ∧ s.visited j = some (o, e))
  ∨ (opAt code j = CALLDEST ∧ s.visited j = some (0, j) ∧ LinkRec s T e j o)

/-- The arrival has been dealt with, or is waiting. -/
def FlowOK (code : Code) (s : Notes) (T : Todo) (X : List Item) (j : Nat) (o : Int)
    (e : Nat) : Prop :=
  Est code s T j o e ∨ Owed s X j o e

/-- The return from a call at `pc` to `d`, which leaves offset `o`. -/
def CallRet (code : Code) (s : Notes) (T : Todo) (X : List Item) (d pc : Nat) (o : Int)
    (e : Nat) : Prop :=
  match s.net d with
  | some v => FlowOK code s T X (pc + 1) (o + v) e
  | none => (pc + 1, o, e) ∈ s.pending d

/-- What holds of an instruction visited at offset `o` from entry `e`. -/
structure MarkOK (code : Code) (s : Notes) (T : Todo) (X : List Item) (pc : Nat) (o : Int)
    (e : Nat) : Prop where
  lt : pc < code.size
  instr : Instruction code pc
  valid : (infoAt code pc).size ≠ 0
  ent : e < code.size
  pops : ((infoAt code pc).pops : Int) - o ≤ (s.inputs e : Int)
  req1 : s.required pc = 1 → opAt code pc = JUMPDEST ∨ opAt code pc = CALLDEST
  req2 : s.required pc = 2 → opAt code pc = CALLDEST
  fall : (infoAt code pc).term = false →
    FlowOK code s T X (pc + (infoAt code pc).size) (offAfter code pc o) e
  jump : (opAt code pc = JUMP ∨ opAt code pc = JUMPI) →
    ∃ d, destination code pc = some d ∧ d < code.size
      ∧ (s.required d = 1 ∨ s.required d = 2)
      ∧ FlowOK code s T X d (offAfter code pc o) e
  call : opAt code pc = CALLSUB →
    ∃ d, destination code pc = some d ∧ d < code.size ∧ s.required d = 2
      ∧ (e, offAfter code pc o) ∈ s.parents d
      ∧ (s.visited d = some (0, d) ∨ Owed s X d 0 d)
      ∧ CallRet code s T X d pc (offAfter code pc o) e
  ret : opAt code pc = RETURNSUB →
    s.returning e = true ∧ (s.net e = some o ∨ (e, o) ∈ T)

/-- What holds of an arrival that is waiting. -/
structure ItemOK (code : Code) (s : Notes) (it : Item) : Prop where
  ent : it.entry < code.size
  push : it.push = destination code it.pc ∨ s.required it.pc = 1 ∨ s.required it.pc = 2

/-- The invariant of the traversal. -/
structure Inv (code : Code) (limit : Nat) (s : Notes) (T : Todo) (X : List Item) : Prop where
  marks : ∀ pc o e, s.visited pc = some (o, e) → MarkOK code s T X pc o e
  items : ∀ it, it ∈ X ++ s.work → ItemOK code s it
  pend : ∀ d r o c, (r, o, c) ∈ s.pending d → destination code r = none ∧ c < code.size
  start : FlowOK code s T X 0 0 0
  lim : ∀ e, s.inputs e ≤ limit
  inputsLt : ∀ e, s.inputs e ≠ 0 → e < code.size
  parentsLt : ∀ j p d, (p, d) ∈ s.parents j → p < code.size
  reqLe : ∀ pc, s.required pc ≤ 2

/-- From `s` to `s'` the notes only grow, and nothing that was owed is
forgotten. -/
structure Grows (code : Code) (s : Notes) (T : Todo) (X : List Item)
    (s' : Notes) (T' : Todo) (X' : List Item) : Prop where
  visited : ∀ pc m, s.visited pc = some m → s'.visited pc = some m
  net : ∀ e v, s.net e = some v → s'.net e = some v
  inputs : ∀ e, s.inputs e ≤ s'.inputs e
  parents : ∀ j x, x ∈ s.parents j → x ∈ s'.parents j
  jumpChildren : ∀ e j, j ∈ s.jumpChildren e → j ∈ s'.jumpChildren e
  returning : ∀ e, s.returning e = true → s'.returning e = true
  req1 : ∀ pc, s.required pc = 1 → s'.required pc = 1 ∨ s'.required pc = 2
  req2 : ∀ pc, s.required pc = 2 → s'.required pc = 2
  netLink : ∀ e j d, NetLink s T e j d → NetLink s' T' e j d
  owed : ∀ j o e, Owed s X j o e → FlowOK code s' T' X' j o e
  pending : ∀ d r o c, (r, o, c) ∈ s.pending d → s.net d = none →
    (s'.net d = none ∧ (r, o, c) ∈ s'.pending d)
    ∨ (∃ v, s'.net d = some v ∧ FlowOK code s' T' X' r (o + v) c)
  todo : ∀ e v, (e, v) ∈ T → s'.net e = some v ∨ (e, v) ∈ T'

section grows

variable {code : Code} {s s' s'' : Notes} {T T' T'' : Todo} {X X' X'' : List Item}

theorem linkRec_grows (g : Grows code s T X s' T' X') {e j : Nat} {d : Int}
    (h : LinkRec s T e j d) : LinkRec s' T' e j d := by
  rcases h with h | ⟨hp, hj, hn⟩
  · exact Or.inl h
  · exact Or.inr ⟨g.parents _ _ hp, g.jumpChildren _ _ hj, g.netLink _ _ _ hn⟩

theorem est_grows (g : Grows code s T X s' T' X') {j : Nat} {o : Int} {e : Nat}
    (h : Est code s T j o e) : Est code s' T' j o e := by
  rcases h with h | ⟨hc, hv⟩ | ⟨hc, hv, hl⟩
  · exact Or.inl h
  · exact Or.inr (Or.inl ⟨hc, g.visited _ _ hv⟩)
  · exact Or.inr (Or.inr ⟨hc, g.visited _ _ hv, linkRec_grows g hl⟩)

theorem flowOK_grows (g : Grows code s T X s' T' X') {j : Nat} {o : Int} {e : Nat}
    (h : FlowOK code s T X j o e) : FlowOK code s' T' X' j o e := by
  rcases h with h | h
  · exact Or.inl (est_grows g h)
  · exact g.owed _ _ _ h

/-- An arrival at `d` from `d` itself at offset 0, once dealt with,
has left `d` visited at offset 0 as its own entry. -/
theorem est_self {T : Todo} {d : Nat} (h : Est code s T d 0 d) (hd : d < code.size) :
    s.visited d = some (0, d) := by
  rcases h with h | ⟨_, hv⟩ | ⟨_, hv, _⟩
  · omega
  · exact hv
  · exact hv

theorem Grows.refl : Grows code s T X s T X where
  visited := fun _ _ h => h
  net := fun _ _ h => h
  inputs := fun _ => Nat.le_refl _
  parents := fun _ _ h => h
  jumpChildren := fun _ _ h => h
  returning := fun _ h => h
  req1 := fun _ h => Or.inl h
  req2 := fun _ h => h
  netLink := fun _ _ _ h => h
  owed := fun _ _ _ h => Or.inr h
  pending := fun _ _ _ _ h hn => Or.inl ⟨hn, h⟩
  todo := fun _ _ h => Or.inr h

theorem Grows.trans (g1 : Grows code s T X s' T' X') (g2 : Grows code s' T' X' s'' T'' X'') :
    Grows code s T X s'' T'' X'' where
  visited := fun _ _ h => g2.visited _ _ (g1.visited _ _ h)
  net := fun _ _ h => g2.net _ _ (g1.net _ _ h)
  inputs := fun e => Nat.le_trans (g1.inputs e) (g2.inputs e)
  parents := fun _ _ h => g2.parents _ _ (g1.parents _ _ h)
  jumpChildren := fun _ _ h => g2.jumpChildren _ _ (g1.jumpChildren _ _ h)
  returning := fun _ h => g2.returning _ (g1.returning _ h)
  req1 := fun pc h => by
    rcases g1.req1 pc h with h1 | h2
    · exact g2.req1 pc h1
    · exact Or.inr (g2.req2 pc h2)
  req2 := fun pc h => g2.req2 pc (g1.req2 pc h)
  netLink := fun _ _ _ h => g2.netLink _ _ _ (g1.netLink _ _ _ h)
  owed := fun _ _ _ h => flowOK_grows g2 (g1.owed _ _ _ h)
  pending := fun d r o c h hn => by
    rcases g1.pending d r o c h hn with ⟨hn1, h1⟩ | ⟨v, hv, hf⟩
    · exact g2.pending d r o c h1 hn1
    · exact Or.inr ⟨v, g2.net _ _ hv, flowOK_grows g2 hf⟩
  todo := fun e v h => by
    rcases g1.todo e v h with h1 | h1
    · exact Or.inl (g2.net _ _ h1)
    · exact g2.todo e v h1

/-- A mark that held before holds after, given what the branch itself
checked of `required`. -/
theorem markOK_grows (g : Grows code s T X s' T' X') {pc : Nat} {o : Int} {e : Nat}
    (hr1 : s'.required pc = 1 → opAt code pc = JUMPDEST ∨ opAt code pc = CALLDEST)
    (hr2 : s'.required pc = 2 → opAt code pc = CALLDEST)
    (h : MarkOK code s T X pc o e) : MarkOK code s' T' X' pc o e where
  lt := h.lt
  instr := h.instr
  valid := h.valid
  ent := h.ent
  pops := by
    have h1 := h.pops
    have h2 := g.inputs e
    omega
  req1 := hr1
  req2 := hr2
  fall := fun ht => flowOK_grows g (h.fall ht)
  jump := fun hj => by
    obtain ⟨d, hd, hlt, hr, hf⟩ := h.jump hj
    refine ⟨d, hd, hlt, ?_, flowOK_grows g hf⟩
    rcases hr with hr | hr
    · exact g.req1 d hr
    · exact Or.inr (g.req2 d hr)
  call := fun hc => by
    obtain ⟨d, hd, hlt, hr, hp, hv, hcr⟩ := h.call hc
    refine ⟨d, hd, hlt, g.req2 d hr, g.parents _ _ hp, ?_, ?_⟩
    · rcases hv with hv | hv
      · exact Or.inl (g.visited _ _ hv)
      · rcases g.owed _ _ _ hv with he | ho
        · exact Or.inl (est_self he hlt)
        · exact Or.inr ho
    · unfold CallRet at hcr ⊢
      cases hn : s.net d with
      | some v =>
        simp only [hn] at hcr
        simp only [g.net _ _ hn]
        exact flowOK_grows g hcr
      | none =>
        simp only [hn] at hcr
        rcases g.pending d _ _ _ hcr hn with ⟨hn', hm⟩ | ⟨v, hv', hf⟩
        · simp only [hn']
          exact hm
        · simp only [hv']
          exact hf
  ret := fun hr => by
    obtain ⟨h1, h2⟩ := h.ret hr
    refine ⟨g.returning _ h1, ?_⟩
    rcases h2 with h2 | h2
    · exact Or.inl (g.net _ _ h2)
    · exact g.todo _ _ h2

theorem itemOK_grows (g : Grows code s T X s' T' X') {it : Item} (h : ItemOK code s it) :
    ItemOK code s' it where
  ent := h.ent
  push := by
    rcases h.push with h1 | h1 | h1
    · exact Or.inl h1
    · exact Or.inr (g.req1 _ h1)
    · exact Or.inr (Or.inr (g.req2 _ h1))

/-- The invariant carries over a step along which the notes grow, given
the marks, items and pending records the step itself made. -/
theorem inv_transfer {limit : Nat} (hinv : Inv code limit s T X)
    (g : Grows code s T X s' T' X')
    (hmarks : ∀ pc o e, s'.visited pc = some (o, e) →
      s.visited pc = some (o, e) ∨ MarkOK code s' T' X' pc o e)
    (hreq : ∀ pc m, s.visited pc = some m →
      (s'.required pc = 1 → opAt code pc = JUMPDEST ∨ opAt code pc = CALLDEST)
      ∧ (s'.required pc = 2 → opAt code pc = CALLDEST))
    (hitems : ∀ it, it ∈ X' ++ s'.work → it ∈ X ++ s.work ∨ ItemOK code s' it)
    (hpend : ∀ d r o c, (r, o, c) ∈ s'.pending d →
      (∃ d', (r, o, c) ∈ s.pending d') ∨ (destination code r = none ∧ c < code.size))
    (hlim : ∀ e, s'.inputs e ≤ limit)
    (hinp : ∀ e, s'.inputs e ≠ 0 → e < code.size)
    (hpar : ∀ j p d, (p, d) ∈ s'.parents j → p < code.size)
    (hrle : ∀ pc, s'.required pc ≤ 2) :
    Inv code limit s' T' X' where
  marks := fun pc o e h => by
    rcases hmarks pc o e h with h1 | h1
    · exact markOK_grows g (hreq pc _ h1).1 (hreq pc _ h1).2 (hinv.marks pc o e h1)
    · exact h1
  items := fun it h => by
    rcases hitems it h with h1 | h1
    · exact itemOK_grows g (hinv.items it h1)
    · exact h1
  pend := fun d r o c h => by
    rcases hpend d r o c h with ⟨d', h1⟩ | h1
    · exact hinv.pend d' r o c h1
    · exact h1
  start := flowOK_grows g hinv.start
  lim := hlim
  inputsLt := hinp
  parentsLt := hpar
  reqLe := hrle

end grows

end Ref
end EIP8337
