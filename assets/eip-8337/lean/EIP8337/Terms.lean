import EIP8337.RecordValid

/-!
# The defined terms agree

`Spec.lean` follows a *path* with two notes beside it: the *entry* of
the *subroutine* that control is in, and the depth of the *data stack*
at that *entry*.  These lemmas say that the notes mean what the EIP's
terms mean.  In valid code the *entry* noted along a *path* is always
an *entry* as the EIP defines one: the first *instruction*, or a
*reachable* `CALLDEST`.  And every *reachable* *instruction* belongs
to a *subroutine*; Constraint 4 says it is exactly one.
-/

namespace EIP8337
open Ann

/-- Control arriving keeps this: it is in the *subroutine* of an *entry*,
and so is every caller on the *return stack*. -/
theorem entry_arrive {code : Code} {j depth e entryDepth : Nat} {returnStack : List Return}
    (ht : Path code (arrive code j depth e entryDepth returnStack))
    (he : Entry code e) (hrs : ∀ f, f ∈ returnStack → Entry code f.entry) :
    Entry code (arrive code j depth e entryDepth returnStack).entry
    ∧ ∀ f, f ∈ (arrive code j depth e entryDepth returnStack).returnStack →
        Entry code f.entry := by
  unfold arrive at ht ⊢
  by_cases hc : opAt code j = CALLDEST
  · simp only [hc, ↓reduceIte] at ht ⊢
    have hj : j < code.size := lt_of_opAt_ne_zero (by rw [hc]; decide)
    exact ⟨⟨⟨_, ht, rfl, hj⟩, Or.inr hc⟩, hrs⟩
  · simp only [hc, ↓reduceIte] at ht ⊢
    exact ⟨he, hrs⟩

/-- Along every *path* of valid code, control is in the *subroutine* of
an *entry*, and so is every caller on the *return stack*. -/
theorem entry_of_path {code : Code} {limit : Nat} (hv : Valid code limit)
    {s : State} (hs : Path code s) :
    Entry code s.entry ∧ ∀ f, f ∈ s.returnStack → Entry code f.entry := by
  induction hs with
  | first =>
    refine ⟨⟨⟨start, Path.first, rfl, ?_⟩, Or.inl rfl⟩, ?_⟩
    · have hne := hv.nonempty
      show 0 < code.size
      omega
    · intro f hf
      simp [start] at hf
  | @step s t hs hst ih =>
    have ht : Path code t := Path.step hs hst
    obtain ⟨he, hrs⟩ := ih
    cases hst with
    | fall hpc hterm => exact entry_arrive ht he hrs
    | jump hop hdest => exact entry_arrive ht he hrs
    | call hop hdest =>
      have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
      obtain ⟨d, hd, hlt, _, hcd⟩ := hv.c3 s.pc ⟨s, hs, rfl, hpc⟩ hop
      rw [hdest] at hd
      cases hd
      refine ⟨⟨⟨_, ht, rfl, hlt⟩, Or.inr hcd⟩, ?_⟩
      intro f hf
      have hf' : f = _ ∨ f ∈ s.returnStack := List.mem_cons.mp hf
      rcases hf' with rfl | h
      · exact he
      · exact hrs f h
    | ret hop hfr =>
      rename_i f rest
      exact entry_arrive ht (hrs f (by rw [hfr]; simp))
        (fun g hg => hrs g (by rw [hfr]; simp [hg]))

/-- In valid code, a *subroutine* is the code of an *entry*. -/
theorem subroutine_entry {code : Code} {limit : Nat} (hv : Valid code limit)
    {e pc : Nat} (h : Subroutine code e pc) : Entry code e := by
  obtain ⟨s, hs, rfl, _, _⟩ := h
  exact (entry_of_path hv hs).1

/-- Every *reachable* *instruction* belongs to a *subroutine*.
Constraint 4 says it is exactly one. -/
theorem reachable_subroutine {code : Code} {pc : Nat} (h : Reachable code pc) :
    ∃ e, Subroutine code e pc := by
  obtain ⟨s, hs, hpc, hlt⟩ := h
  exact ⟨s.entry, s, hs, rfl, hpc, hlt⟩

#print axioms subroutine_entry

end EIP8337
