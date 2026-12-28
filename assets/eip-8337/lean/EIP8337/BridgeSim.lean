import EIP8337.Spec
import EIP8337.Paths

/-!
# The bridge: a path with notes is a path

`Spec.lean` states the EIP over bare paths.  The proofs work with
paths that carry notes (`Ann.lean`).  This file shows that erasing the
notes turns the one kind of path into the other, step for step.
-/

namespace EIP8337

variable {code : Code}

/-- A state with its notes erased. -/
def erase (s : Ann.State) : State :=
  { pc := s.pc, depth := s.depth, returnStack := s.returnStack.map (·.address) }

theorem erase_arrive {j depth e entryDepth : Nat} {rs : List Ann.Return} :
    erase (Ann.arrive code j depth e entryDepth rs)
      = { pc := j, depth := depth, returnStack := rs.map (·.address) } := by
  unfold erase
  rw [arrive_pc, arrive_depth, arrive_returnStack]

/-- A step with notes is a step. -/
theorem sim {s t : Ann.State} (h : Ann.ControlFlow code s t) :
    ControlFlow code (erase s) (erase t) := by
  cases h with
  | fall hpc hterm =>
    rw [erase_arrive]
    exact ControlFlow.next (s := erase s) hpc hterm
  | jump hop hd =>
    rw [erase_arrive]
    exact ControlFlow.jump (s := erase s) hop hd
  | call hop hd => exact ControlFlow.call (s := erase s) hop hd
  | ret hop hfr =>
    rename_i f rest
    rw [erase_arrive]
    refine ControlFlow.ret (s := erase s) hop ?_
    show s.returnStack.map (·.address) = f.address :: rest.map (·.address)
    rw [hfr]
    rfl

/-- A step from a state with its notes erased is a step with notes. -/
theorem sim_back {x b : State} (h : ControlFlow code x b) :
    ∀ s : Ann.State, erase s = x → ∃ t, Ann.ControlFlow code s t ∧ erase t = b := by
  cases h with
  | next hpc hterm =>
    intro s he
    subst he
    exact ⟨_, Ann.ControlFlow.fall hpc hterm, erase_arrive⟩
  | jump hop hd =>
    intro s he
    subst he
    exact ⟨_, Ann.ControlFlow.jump hop hd, erase_arrive⟩
  | call hop hd =>
    intro s he
    subst he
    exact ⟨_, Ann.ControlFlow.call hop hd, rfl⟩
  | ret hop hrs =>
    rename_i addr rest
    intro s he
    subst he
    have hrs' : s.returnStack.map (·.address) = addr :: rest := hrs
    cases hs : s.returnStack with
    | nil =>
      rw [hs] at hrs'
      cases hrs'
    | cons f fs =>
      rw [hs] at hrs'
      have h1 : f.address = addr := List.head_eq_of_cons_eq hrs'
      have h2 : fs.map (·.address) = rest := List.tail_eq_of_cons_eq hrs'
      refine ⟨_, Ann.ControlFlow.ret hop hs, ?_⟩
      rw [erase_arrive, h1, h2]
      rfl

theorem path_erase {s : Ann.State} (h : Ann.Path code s) : Path code (erase s) := by
  induction h with
  | first => exact Path.first
  | step _ hst ih => exact Path.step ih (sim hst)

theorem path_lift {b : State} (h : Path code b) : ∃ s, Ann.Path code s ∧ erase s = b := by
  induction h with
  | first => exact ⟨Ann.start, Ann.Path.first, rfl⟩
  | step _ hst ih =>
    obtain ⟨s, hs, he⟩ := ih
    obtain ⟨t, ht, het⟩ := sim_back hst s he
    exact ⟨t, Ann.Path.step hs ht, het⟩

theorem reachable_iff {pc : Nat} : Reachable code pc ↔ Ann.Reachable code pc := by
  constructor
  · rintro ⟨b, hb, hpc, hlt⟩
    obtain ⟨s, hs, he⟩ := path_lift hb
    exact ⟨s, hs, by rw [← hpc, ← he]; rfl, hlt⟩
  · rintro ⟨s, hs, hpc, hlt⟩
    exact ⟨erase s, path_erase hs, hpc, hlt⟩

/-! ## Bare paths -/

theorem bare_within_path {a t : State} (ha : Path code a) (hw : Within code a t) :
    Path code t := by
  induction hw with
  | here => exact ha
  | step _ hst _ ih => exact Path.step ih hst

theorem bare_within_trans {a b c : State} (hab : Within code a b)
    (hb : ∃ above, b.returnStack = above ++ a.returnStack) (hbc : Within code b c) :
    Within code a c := by
  induction hbc with
  | here => exact hab
  | step _ hst hsuf ih =>
    obtain ⟨above, hb'⟩ := hb
    obtain ⟨above', hu⟩ := hsuf
    exact Within.step ih hst ⟨above' ++ above, by rw [hu, hb', List.append_assoc]⟩

/-- A step from a `CALLSUB` is the call. -/
theorem call_inv {t c : State} (hop : opAt code t.pc = CALLSUB) (h : ControlFlow code t c) :
    c.returnStack = (t.pc + 1) :: t.returnStack ∧ c.depth = t.depth - 1 := by
  have hinfo : infoAt code t.pc = ⟨1, 1, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_callsub
  cases h with
  | next hpc hterm =>
    rw [hinfo] at hterm
    simp at hterm
  | jump hj _ =>
    rcases hj with h1 | h1 <;> (rw [hop] at h1; exact absurd h1 (by decide))
  | call _ _ => exact ⟨rfl, rfl⟩
  | ret hr _ =>
    rw [hop] at hr
    exact absurd hr (by decide)

/-- A step from a `RETURNSUB` is the return. -/
theorem ret_inv {r u : State} (hop : opAt code r.pc = RETURNSUB) (h : ControlFlow code r u) :
    ∃ address, r.returnStack = address :: u.returnStack ∧ u.depth = r.depth := by
  have hinfo : infoAt code r.pc = ⟨1, 0, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_returnsub
  cases h with
  | next hpc hterm =>
    rw [hinfo] at hterm
    simp at hterm
  | jump hj _ =>
    rcases hj with h1 | h1 <;> (rw [hop] at h1; exact absurd h1 (by decide))
  | call hc _ =>
    rw [hop] at hc
    exact absurd hc (by decide)
  | ret _ hrs => exact ⟨_, hrs, rfl⟩

/-- What stays in a subroutine has the return stack it was entered with. -/
theorem stays_rs {a t : State} (h : Stays code a t) : t.returnStack = a.returnStack := by
  induction h with
  | here => rfl
  | step _ _ hrs _ ih => rw [hrs, ih]
  | over _ hop hcall hret hst _ ih =>
    obtain ⟨hc, _⟩ := call_inv hop hcall
    obtain ⟨addr, hr, _⟩ := ret_inv hret.2.1 hst
    rw [hret.2.2, hc] at hr
    have h2 : _ = _ := List.tail_eq_of_cons_eq hr
    rw [← h2, ih]

/-- What stays in a subroutine is within it. -/
theorem stays_within {a t : State} (h : Stays code a t) : Within code a t := by
  induction h with
  | here => exact Within.here
  | step hs hst hrs _ ih => exact Within.step ih hst ⟨[], by rw [hrs, stays_rs hs]; rfl⟩
  | @over t c r u hs hop hcall hret hst hnc ih =>
    obtain ⟨hc, _⟩ := call_inv hop hcall
    have hsuf : ∃ above, c.returnStack = above ++ a.returnStack :=
      ⟨[t.pc + 1], by rw [hc, stays_rs hs]; rfl⟩
    have h1 := Within.step ih hcall hsuf
    have h2 := bare_within_trans h1 hsuf hret.1
    refine Within.step h2 hst ⟨[], ?_⟩
    rw [stays_rs (Stays.over hs hop hcall hret hst hnc)]
    rfl

end EIP8337
