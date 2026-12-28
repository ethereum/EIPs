import EIP8337.Record

/-!
# Theorem 1: a code with a good record is valid

`check_sound`, at the end: if the checker accepts a record for a code,
the code meets the five constraints.

Nothing in this file states the EIP: `Spec.lean` does that.  The
definitions here (`ReturnOK`, `ReturnStackOK`, `Inv`, `WithinOK`) are
machinery of the proof.

The proof is one invariant, `Inv`, that holds of every state on every
path:

* the instruction there is marked with the state's own stack offset
  and entry;
* the entry's demand is met by the depth of the data stack at the
  entry;
* and every return address on the return stack will do: if the callee
  returns, the record lets control pass to that address at the offset
  the return will bring (`ReturnStackOK`).

`inv_arrive` shows that control arriving where the record says it may
keeps the invariant.  `inv_step` takes each of the four kinds of
control flow to such an arrival, and `inv_path` follows the path.
Each constraint is then read off the invariant (`c1_of_good` to
`c5_demand`).  The limit on a demand needs one more fact, carried
along a path for as long as a subroutine has not returned
(`within_ok`).

Every step is checked by Lean.  The last line prints the axioms the
theorem rests on, which should be Lean's three standard ones and
nothing else.
-/

namespace EIP8337
open Ann

theorem opAt_of_ge {code : Code} {pc : Nat} (h : code.size ≤ pc) :
    opAt code pc = 0 := by
  unfold opAt
  split
  · omega
  · rfl

theorem lt_of_opAt_ne_zero {code : Code} {pc : Nat} (h : opAt code pc ≠ 0) :
    pc < code.size := by
  apply Classical.byContradiction
  intro hn
  exact h (opAt_of_ge (by omega))

theorem whenSome_some {α : Type} {o : Option α} {p : α → Prop} {v : α}
    (h : whenSome o p) (hv : o = some v) : p v := by
  subst hv
  exact h

theorem needSome_some {α : Type} {o : Option α} {p : α → Prop} {v : α}
    (h : needSome o p) (hv : o = some v) : p v := by
  subst hv
  exact h

/-- What the record promises of a return address on the return stack:
if the callee returns, control passes to the return address; and the
caller's demand is met below its entryDepth. -/
def ReturnOK (code : Code) (r : Record) (f : Return) : Prop :=
  (∀ w, r.net f.callee = some w →
    Flows code r f.address ((f.depth : Int) - (f.entryDepth : Int) + w) f.entry)
  ∧ (r.demand f.entry : Int) ≤ (f.entryDepth : Int)
  ∧ f.entry < code.size

/-- What the record promises of the return stack, for the subroutine
of entry `e` that began with the data stack `b` deep. -/
def ReturnStackOK (code : Code) (r : Record) : Nat → Nat → List Return → Prop
  | e, _, [] => r.top e = true
  | e, b, f :: fs =>
    (∀ v, r.net e = some v →
      r.net f.callee = some ((b : Int) - (f.depth : Int) + v))
    ∧ ReturnOK code r f ∧ ReturnStackOK code r f.entry f.entryDepth fs

/-- What holds of every reachable state, given a good record. -/
structure Inv (code : Code) (r : Record) (s : State) : Prop where
  mark : s.pc < code.size → r.mark s.pc = some (s.stackOffset, s.entry)
  dem : (r.demand s.entry : Int) ≤ (s.entryDepth : Int)
  ent : s.entry < code.size
  returnStack : ReturnStackOK code r s.entry s.entryDepth s.returnStack

theorem inv_arrive {code : Code} {r : Record} {j depth e entryDepth : Nat} {returnStack : List Return}
    (hf : Flows code r j ((depth : Int) - (entryDepth : Int)) e)
    (hd : (r.demand e : Int) ≤ (entryDepth : Int)) (he : e < code.size)
    (hfr : ReturnStackOK code r e entryDepth returnStack) :
    Inv code r (arrive code j depth e entryDepth returnStack) := by
  unfold arrive
  by_cases hc : opAt code j = CALLDEST
  · have hj : j < code.size := lt_of_opAt_ne_zero (by rw [hc]; decide)
    have h := hf hj
    simp only [hc, ↓reduceIte] at h
    obtain ⟨hm, hnet, hdem, htop⟩ := h
    simp only [hc, ↓reduceIte]
    refine ⟨?_, ?_, ?_, ?_⟩
    · intro _
      simp [State.stackOffset]
      exact hm
    · simp
      by_cases h0 : r.demand j = 0
      · omega
      · have := hdem h0
        omega
    · simp
      omega
    · cases returnStack with
      | nil =>
        simp [ReturnStackOK] at hfr ⊢
        exact htop hfr
      | cons f fs =>
        simp only [ReturnStackOK] at hfr ⊢
        obtain ⟨h1, h2, h3⟩ := hfr
        refine ⟨?_, h2, h3⟩
        intro v hv
        have h4 := whenSome_some hnet hv
        have h5 := h1 _ h4
        rw [h5]
        congr 1
        omega
  · simp only [hc, ↓reduceIte]
    refine ⟨?_, hd, he, hfr⟩
    intro hj
    have h := hf hj
    simp only [hc, ↓reduceIte] at h
    simpa [State.stackOffset] using h

theorem info_callsub : opcodeInfo CALLSUB = ⟨1, 1, 0, true⟩ := by decide
theorem info_returnsub : opcodeInfo RETURNSUB = ⟨1, 0, 0, true⟩ := by decide
theorem info_jump : opcodeInfo JUMP = ⟨1, 1, 0, true⟩ := by decide
theorem info_jumpi : opcodeInfo JUMPI = ⟨1, 2, 0, false⟩ := by decide

theorem goodMark_of_inv {code : Code} {limit : Nat} {r : Record} {s : State}
    (hg : Good code limit r) (hi : Inv code r s) (hpc : s.pc < code.size) :
    GoodMark code r s.pc s.stackOffset s.entry := by
  have hat := hg.2.2.2.2.2 s.pc hpc
  unfold GoodAt at hat
  rw [hi.mark hpc] at hat
  exact hat

theorem inv_start {code : Code} {limit : Nat} {r : Record} (hg : Good code limit r) :
    Inv code r start := by
  obtain ⟨hne, hmark, htop, hdem, _, _⟩ := hg
  refine ⟨?_, ?_, ?_, ?_⟩
  · intro _
    simpa [start, State.stackOffset] using hmark
  · simp [start, hdem]
  · simp only [start]
    omega
  · simpa [start, ReturnStackOK] using htop

theorem pops_le_depth {code : Code} {limit : Nat} {r : Record} {s : State}
    (hg : Good code limit r) (hi : Inv code r s) (hpc : s.pc < code.size) :
    (infoAt code s.pc).pops ≤ s.depth := by
  obtain ⟨_, _, hpops, _⟩ := goodMark_of_inv hg hi hpc
  have hd := hi.dem
  unfold State.stackOffset at hpops
  omega

theorem inv_step {code : Code} {limit : Nat} {r : Record} {s t : State}
    (hg : Good code limit r) (hi : Inv code r s) (hst : ControlFlow code s t) :
    Inv code r t := by
  cases hst with
  | fall hpc hterm =>
    obtain ⟨_, _, _, hfall, _⟩ := goodMark_of_inv hg hi hpc
    have hfl := hfall hterm
    have hle := pops_le_depth hg hi hpc
    have heq : ((s.depth - (infoAt code s.pc).pops + (infoAt code s.pc).pushes : Nat) : Int)
        - (s.entryDepth : Int) = offAfter code s.pc s.stackOffset := by
      unfold offAfter State.stackOffset
      omega
    rw [← heq] at hfl
    exact inv_arrive hfl hi.dem hi.ent hi.returnStack
  | jump hop hpush =>
    have hpc : s.pc < code.size :=
      lt_of_opAt_ne_zero (by rcases hop with h | h <;> rw [h] <;> decide)
    obtain ⟨_, _, _, _, hjump, _⟩ := goodMark_of_inv hg hi hpc
    obtain ⟨_, _, _, hfl⟩ := needSome_some (hjump hop) hpush
    have hle := pops_le_depth hg hi hpc
    have hp : (infoAt code s.pc).pushes = 0 := by
      unfold infoAt
      rcases hop with h | h <;> rw [h] <;> decide
    have heq : ((s.depth - (infoAt code s.pc).pops : Nat) : Int)
        - (s.entryDepth : Int) = offAfter code s.pc s.stackOffset := by
      unfold offAfter State.stackOffset
      omega
    rw [← heq] at hfl
    exact inv_arrive hfl hi.dem hi.ent hi.returnStack
  | call hop hpush =>
    have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
    obtain ⟨_, _, _, _, _, hcall, _⟩ := goodMark_of_inv hg hi hpc
    obtain ⟨hlt, _, _, hmark, hdem, hwhen⟩ := needSome_some (hcall hop) hpush
    have hle := pops_le_depth hg hi hpc
    have hinfo : infoAt code s.pc = ⟨1, 1, 0, true⟩ := by
      unfold infoAt
      rw [hop]
      exact info_callsub
    have hoff : offAfter code s.pc s.stackOffset = (s.depth : Int) - (s.entryDepth : Int) - 1 := by
      unfold offAfter State.stackOffset
      rw [hinfo]
      simp
    rw [hinfo] at hle
    rw [hoff] at hdem hwhen
    have hd := hi.dem
    refine ⟨?_, ?_, ?_, ?_⟩
    · intro _
      simp [State.stackOffset]
      exact hmark
    · simp only
      omega
    · simp only
      omega
    · simp only [ReturnStackOK]
      refine ⟨?_, ⟨?_, hi.dem, hi.ent⟩, hi.returnStack⟩
      · intro v hv
        rw [hv]
        congr 1
        omega
      · intro w hw
        have hfl := whenSome_some hwhen hw
        have heq : ((s.depth - 1 : Nat) : Int) - (s.entryDepth : Int) + w
            = (s.depth : Int) - (s.entryDepth : Int) - 1 + w := by omega
        simp only
        rw [heq]
        exact hfl
  | ret hop hfr =>
    rename_i f rest
    have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
    obtain ⟨_, _, _, _, _, _, hret⟩ := goodMark_of_inv hg hi hpc
    obtain ⟨hnet, _⟩ := hret hop
    have hfs := hi.returnStack
    rw [hfr] at hfs
    simp only [ReturnStackOK] at hfs
    obtain ⟨hchain, ⟨hflow, hdemf, hentf⟩, hrest⟩ := hfs
    have hfl := hflow _ (hchain _ hnet)
    have heq : (f.depth : Int) - (f.entryDepth : Int)
        + ((s.entryDepth : Int) - (f.depth : Int) + s.stackOffset)
        = (s.depth : Int) - (f.entryDepth : Int) := by
      unfold State.stackOffset
      omega
    rw [heq] at hfl
    exact inv_arrive hfl hdemf hentf hrest

theorem inv_path {code : Code} {limit : Nat} {r : Record} {s : State}
    (hg : Good code limit r) (hr : Path code s) : Inv code r s := by
  induction hr with
  | first => exact inv_start hg
  | step _ hst ih => exact inv_step hg ih hst

theorem lt_of_jump {code : Code} {pc : Nat}
    (hop : opAt code pc = JUMP ∨ opAt code pc = JUMPI) : pc < code.size :=
  lt_of_opAt_ne_zero (by rcases hop with h | h <;> rw [h] <;> decide)

theorem c1_of_good {code : Code} {limit : Nat} {r : Record}
    (hg : Good code limit r) : Constraint1 code := by
  intro pc hr
  obtain ⟨s, hs, rfl, hpc⟩ := hr
  exact (goodMark_of_inv hg (inv_path hg hs) hpc).1

theorem c2_of_good {code : Code} {limit : Nat} {r : Record}
    (hg : Good code limit r) : Constraint2 code := by
  intro pc hr hop
  obtain ⟨s, hs, rfl, _⟩ := hr
  have hi := inv_path hg hs
  obtain ⟨_, _, _, _, hjump, _⟩ := goodMark_of_inv hg hi (lt_of_jump hop)
  have hn := hjump hop
  cases hpb : destination code s.pc with
  | none =>
    rw [hpb] at hn
    exact False.elim hn
  | some d =>
    obtain ⟨hlt, hins, hlab, _⟩ := needSome_some hn hpb
    exact ⟨d, rfl, hlt, hins, hlab⟩

theorem c3_of_good {code : Code} {limit : Nat} {r : Record}
    (hg : Good code limit r) : Constraint3 code := by
  intro pc hr hop
  obtain ⟨s, hs, rfl, hpc⟩ := hr
  have hi := inv_path hg hs
  obtain ⟨_, _, _, _, _, hcall, _⟩ := goodMark_of_inv hg hi hpc
  have hn := hcall hop
  cases hpb : destination code s.pc with
  | none =>
    rw [hpb] at hn
    exact False.elim hn
  | some d =>
    obtain ⟨hlt, hins, hcd, _⟩ := needSome_some hn hpb
    exact ⟨d, rfl, hlt, hins, hcd⟩

theorem net_at_return {code : Code} {limit : Nat} {r : Record} {s : State}
    {f : Return} {fs : List Return}
    (hg : Good code limit r) (hs : Path code s)
    (hop : opAt code s.pc = RETURNSUB) (hf : s.returnStack = f :: fs) :
    r.net f.callee = some ((s.depth : Int) - (f.depth : Int)) := by
  have hi := inv_path hg hs
  have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
  obtain ⟨_, _, _, _, _, _, hret⟩ := goodMark_of_inv hg hi hpc
  obtain ⟨hnet, _⟩ := hret hop
  have hfs := hi.returnStack
  rw [hf] at hfs
  simp only [ReturnStackOK] at hfs
  rw [hfs.1 _ hnet]
  congr 1
  unfold State.stackOffset
  omega

theorem c4_of_good {code : Code} {limit : Nat} {r : Record}
    (hg : Good code limit r) : Constraint4 code := by
  refine ⟨?_, ?_, ?_⟩
  · intro pc o o' h1 h2
    obtain ⟨s, hs, rfl, hlt, rfl⟩ := h1
    obtain ⟨t, ht, hpc, _, rfl⟩ := h2
    have m1 := (inv_path hg hs).mark hlt
    have m2 := (inv_path hg ht).mark (by omega)
    rw [hpc, m1] at m2
    simp at m2
    exact m2.1
  · intro e v v' h1 h2
    obtain ⟨s, f, fs, hs, hsop, hsf, rfl, rfl⟩ := h1
    obtain ⟨t, g, gs, ht, htop, htf, hgeq, rfl⟩ := h2
    have n1 := net_at_return hg hs hsop hsf
    have n2 := net_at_return hg ht htop htf
    rw [hgeq, n1] at n2
    simp at n2
    omega
  · intro pc e e' h1 h2
    obtain ⟨s, hs, rfl, rfl, hlt⟩ := h1
    obtain ⟨t, ht, rfl, hpc, _⟩ := h2
    have m1 := (inv_path hg hs).mark hlt
    have m2 := (inv_path hg ht).mark (by omega)
    rw [hpc, m1] at m2
    simp at m2
    exact m2.2

theorem c5_items {code : Code} {limit : Nat} {r : Record} (hg : Good code limit r) :
    ∀ s, Path code s → s.pc < code.size → (infoAt code s.pc).pops ≤ s.depth := by
  intro s hr hpc
  exact pops_le_depth hg (inv_path hg hr) hpc

theorem c5_address {code : Code} {limit : Nat} {r : Record} (hg : Good code limit r) :
    ∀ s, Path code s → opAt code s.pc = RETURNSUB → s.returnStack ≠ [] := by
  intro s hr hop hnil
  have hi := inv_path hg hr
  have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
  obtain ⟨_, _, _, _, _, _, hret⟩ := goodMark_of_inv hg hi hpc
  obtain ⟨_, htop⟩ := hret hop
  have hfs := hi.returnStack
  rw [hnil] at hfs
  simp only [ReturnStackOK] at hfs
  rw [htop] at hfs
  cases hfs

theorem arrive_returnStack {code : Code} {j depth e entryDepth : Nat}
    {returnStack : List Return} :
    (arrive code j depth e entryDepth returnStack).returnStack = returnStack := by
  unfold arrive
  split <;> rfl

/-- Arriving keeps a bound on the demand.  `B` is a depth of the data
stack and `D` a demand: if `e`'s demand is within `D` of `B`, and the
depth on arrival is too, then so is the demand of the entry arrived in. -/
theorem arrive_demand {code : Code} {r : Record} {j depth e entryDepth : Nat}
    {returnStack : List Return} {B D : Int}
    (hf : Flows code r j ((depth : Int) - (entryDepth : Int)) e)
    (hcur : (r.demand e : Int) - ((entryDepth : Int) - B) ≤ D)
    (hdep : B - (depth : Int) ≤ D) :
    (r.demand (arrive code j depth e entryDepth returnStack).entry : Int)
        - (((arrive code j depth e entryDepth returnStack).entryDepth : Int) - B) ≤ D := by
  unfold arrive
  by_cases hc : opAt code j = CALLDEST
  · have hj : j < code.size := lt_of_opAt_ne_zero (by rw [hc]; decide)
    have h := hf hj
    simp only [hc, ↓reduceIte] at h ⊢
    obtain ⟨_, _, hdem, _⟩ := h
    by_cases h0 : r.demand j = 0
    · omega
    · have := hdem h0
      omega
  · simp only [hc, ↓reduceIte]
    exact hcur

theorem step_cases {code : Code} {limit : Nat} {r : Record} {s t : State}
    (hg : Good code limit r) (hi : Inv code r s) (hst : ControlFlow code s t) :
    (∃ j depth, t = arrive code j depth s.entry s.entryDepth s.returnStack
        ∧ Flows code r j ((depth : Int) - (s.entryDepth : Int)) s.entry
        ∧ (s.entryDepth : Int) - (depth : Int) ≤ (r.demand s.entry : Int))
    ∨ (∃ f, t.returnStack = f :: s.returnStack ∧ f.entry = s.entry ∧ f.entryDepth = s.entryDepth
        ∧ (r.demand t.entry : Int) - ((t.entryDepth : Int) - (s.entryDepth : Int))
            ≤ (r.demand s.entry : Int))
    ∨ (∃ f rest, s.returnStack = f :: rest
        ∧ t = arrive code f.address s.depth f.entry f.entryDepth rest
        ∧ Flows code r f.address ((s.depth : Int) - (f.entryDepth : Int)) f.entry
        ∧ (s.entryDepth : Int) - (s.depth : Int) ≤ (r.demand s.entry : Int)) := by
  cases hst with
  | fall hpc hterm =>
    obtain ⟨_, _, hpops, hfall, _⟩ := goodMark_of_inv hg hi hpc
    have hfl := hfall hterm
    have hle := pops_le_depth hg hi hpc
    have heq : ((s.depth - (infoAt code s.pc).pops + (infoAt code s.pc).pushes : Nat) : Int)
        - (s.entryDepth : Int) = offAfter code s.pc s.stackOffset := by
      unfold offAfter State.stackOffset
      omega
    rw [← heq] at hfl
    unfold State.stackOffset at hpops
    exact Or.inl ⟨_, _, rfl, hfl, by omega⟩
  | jump hop hpush =>
    have hpc := lt_of_jump hop
    obtain ⟨_, _, hpops, _, hjump, _⟩ := goodMark_of_inv hg hi hpc
    obtain ⟨_, _, _, hfl⟩ := needSome_some (hjump hop) hpush
    have hle := pops_le_depth hg hi hpc
    have hp : (infoAt code s.pc).pushes = 0 := by
      unfold infoAt
      rcases hop with h | h <;> rw [h] <;> decide
    have heq : ((s.depth - (infoAt code s.pc).pops : Nat) : Int)
        - (s.entryDepth : Int) = offAfter code s.pc s.stackOffset := by
      unfold offAfter State.stackOffset
      omega
    rw [← heq] at hfl
    unfold State.stackOffset at hpops
    exact Or.inl ⟨_, _, rfl, hfl, by omega⟩
  | call hop hpush =>
    have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
    obtain ⟨_, _, _, _, _, hcall, _⟩ := goodMark_of_inv hg hi hpc
    obtain ⟨_, _, _, _, hdem, _⟩ := needSome_some (hcall hop) hpush
    have hle := pops_le_depth hg hi hpc
    have hinfo : infoAt code s.pc = ⟨1, 1, 0, true⟩ := by
      unfold infoAt
      rw [hop]
      exact info_callsub
    have hoff : offAfter code s.pc s.stackOffset = (s.depth : Int) - (s.entryDepth : Int) - 1 := by
      unfold offAfter State.stackOffset
      rw [hinfo]
      simp
    rw [hinfo] at hle
    rw [hoff] at hdem
    refine Or.inr (Or.inl ⟨_, rfl, rfl, rfl, ?_⟩)
    simp only
    omega
  | ret hop hfr =>
    rename_i f rest
    have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
    obtain ⟨_, _, hpops, _, _, _, hret⟩ := goodMark_of_inv hg hi hpc
    obtain ⟨hnet, _⟩ := hret hop
    have hinfo : infoAt code s.pc = ⟨1, 0, 0, true⟩ := by
      unfold infoAt
      rw [hop]
      exact info_returnsub
    rw [hinfo] at hpops
    have hfs := hi.returnStack
    rw [hfr] at hfs
    simp only [ReturnStackOK] at hfs
    obtain ⟨hchain, ⟨hflow, _, _⟩, _⟩ := hfs
    have hfl := hflow _ (hchain _ hnet)
    have heq : (f.depth : Int) - (f.entryDepth : Int)
        + ((s.entryDepth : Int) - (f.depth : Int) + s.stackOffset)
        = (s.depth : Int) - (f.entryDepth : Int) := by
      unfold State.stackOffset
      omega
    rw [heq] at hfl
    unfold State.stackOffset at hpops
    exact Or.inr (Or.inr ⟨f, rest, hfr, rfl, hfl, by simp at hpops; omega⟩)

def WithinOK (r : Record) (s t : State) : Prop :=
  ∃ above, t.returnStack = above ++ s.returnStack
    ∧ (r.demand t.entry : Int) - ((t.entryDepth : Int) - (s.entryDepth : Int))
        ≤ (r.demand s.entry : Int)
    ∧ ∀ f, f ∈ above →
        (r.demand f.entry : Int) - ((f.entryDepth : Int) - (s.entryDepth : Int))
          ≤ (r.demand s.entry : Int)

theorem within_ok {code : Code} {limit : Nat} {r : Record} {s t : State}
    (hg : Good code limit r) (hs : Path code s) (hw : Within code s t) :
    Path code t ∧ WithinOK r s t := by
  induction hw with
  | here => exact ⟨hs, [], by simp, by omega, by simp⟩
  | @step t u _ hst hsuf ih =>
    obtain ⟨hrt, above, hfr, hcur, hall⟩ := ih
    refine ⟨Path.step hrt hst, ?_⟩
    rcases step_cases hg (inv_path hg hrt) hst with
      ⟨j, depth, hu, hfl, hdp⟩ | ⟨f, huf, hfe, hfb, hdem⟩ | ⟨f, rest, htf, hu, hfl, hrd⟩
    · have h1 := arrive_demand (returnStack := t.returnStack)
        (B := (s.entryDepth : Int)) (D := (r.demand s.entry : Int)) hfl hcur (by omega)
      have h2 : u.returnStack = t.returnStack := by rw [hu]; exact arrive_returnStack
      rw [← hu] at h1
      exact ⟨above, by rw [h2, hfr], h1, hall⟩
    · refine ⟨f :: above, by rw [huf, hfr]; rfl, by omega, ?_⟩
      intro g hgm
      cases hgm with
      | head => rw [hfe, hfb]; exact hcur
      | tail _ h => exact hall g h
    · obtain ⟨above', hsuf'⟩ := hsuf
      have h2 : u.returnStack = rest := by rw [hu]; exact arrive_returnStack
      rw [h2] at hsuf'
      rw [htf] at hfr
      cases above with
      | nil =>
        simp at hfr
        have hlen := congrArg List.length hsuf'
        rw [← hfr] at hlen
        simp at hlen
        omega
      | cons g above'' =>
        simp at hfr
        obtain ⟨hfg, hrest⟩ := hfr
        have hk := hall g (by simp)
        rw [← hfg] at hk
        have h1 := arrive_demand (returnStack := rest)
          (B := (s.entryDepth : Int)) (D := (r.demand s.entry : Int)) hfl hk (by omega)
        rw [← hu] at h1
        refine ⟨above'', by rw [h2]; exact hrest, h1, ?_⟩
        intro k hk'
        exact hall k (by simp [hk'])

theorem c5_demand {code : Code} {limit : Nat} {r : Record} (hg : Good code limit r) :
    ∀ e d, Demand code e d → d ≤ (limit : Int) := by
  intro e d h
  obtain ⟨s, t, hs, rfl, hw, hpc, rfl⟩ := h
  obtain ⟨hrt, above, _, hcur, _⟩ := within_ok hg hs hw
  obtain ⟨_, _, hpops, _⟩ := goodMark_of_inv hg (inv_path hg hrt) hpc
  have hlim := hg.2.2.2.2.1 s.entry (inv_path hg hs).ent
  unfold State.stackOffset at hpops
  omega

theorem good_valid {code : Code} {limit : Nat} {r : Record}
    (hg : Good code limit r) : Valid code limit :=
  ⟨hg.1, c1_of_good hg, c2_of_good hg, c3_of_good hg, c4_of_good hg,
   ⟨c5_items hg, c5_address hg, c5_demand hg⟩⟩

theorem check_sound (code : Code) (limit : Nat) (r : Record)
    (h : check code limit r = true) : Valid code limit :=
  good_valid (of_decide_eq_true h)

#print axioms check_sound

end EIP8337
