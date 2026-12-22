import EIP8337.CompleteVisit

/-!
# Completeness: one step, and the traversal
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- The arrival in hand has been dealt with. -/
theorem cinv_discharge {s : Notes} {it : Item} (hc : CInv code s [] [it]) :
    CInv code s [] [] :=
  { hc with items := fun x hx => hc.items x (List.mem_append_right _ hx) }

/-- Taking an arrival off the list. -/
theorem inv_pop {s : Notes} {item : Item} {work : List Item}
    (hinv : Inv code limit s [] []) (hw : s.work = item :: work) :
    Inv code limit { s with work := work } [] [item] :=
  inv_transfer hinv
    (grows_simple (fun _ _ h => h) rfl (fun _ => Nat.le_refl _) (fun _ _ h => h)
      (fun _ _ h => h) (fun _ h => h) (fun _ h => Or.inl h) (fun _ h => h)
      (fun _ _ h => h) (fun _ _ h => h) (fun _ h => h)
      (fun x hx => by
        have hx' : x ∈ s.work := hx
        rw [hw] at hx'
        exact Or.inl hx'))
    (fun _ _ _ h => Or.inl h)
    (fun pc m h => ⟨(hinv.marks pc m.1 m.2 h).req1, (hinv.marks pc m.1 m.2 h).req2⟩)
    (fun x hx => by
      have hx' : x ∈ item :: work := hx
      rw [← hw] at hx'
      exact Or.inl hx')
    (fun d _ _ _ h => Or.inl ⟨d, h⟩)
    hinv.lim hinv.inputsLt hinv.parentsLt hinv.reqLe

theorem cinv_pop {s : Notes} {item : Item} {work : List Item}
    (hc : CInv code s [] []) (hw : s.work = item :: work) :
    CInv code { s with work := work } [] [item] :=
  { hc with
    items := fun x hx => hc.items x (by
      have hx' : x ∈ item :: work := hx
      rw [← hw] at hx'
      exact hx') }

/-- In valid code, a step of the traversal is never rejected. -/
theorem step_complete (hv : Valid code limit) {s : Notes} {it : Item}
    (hinv : Inv code limit s [] [it]) (hc : CInv code s [] [it])
    (hp : ∀ d, code.size ≤ d → s.pending d = [])
    (hb : 2 + code.size + waiting code.size s ≤ budget code) {r : Option Notes}
    (h : step code limit (budget code) s it = r) :
    ∃ s', r = some s' ∧ CInv code s' [] []
      ∧ phi code.size s' ≤ phi code.size s
      ∧ phi code.size s' + waiting code.size s' ≤ phi code.size s + waiting code.size s + 1
      ∧ (∀ d, code.size ≤ d → s'.pending d = []) := by
  have hit := hc.items it (List.mem_append_left _ (List.mem_singleton.mpr rfl))
  have hitI := hinv.items it (List.mem_append_left _ (List.mem_singleton.mpr rfl))
  simp only [step] at h
  split at h
  · exact ⟨s, h.symm, cinv_discharge hc, Nat.le_refl _, by omega, hp⟩
  · rename_i hlt
    have hpc : it.pc < code.size := by omega
    obtain ⟨a, ha⟩ := hit.ent
    obtain ⟨d, hw, _⟩ := hit.pre a ha
    have hpath := within_path ha.1 hw
    have hins : Instruction code it.pc := by
      have h1 := (path_instr hv hpath).1 (by rw [arrive_pc]; exact hpc)
      rw [arrive_pc] at h1
      exact h1
    have hre : Reachable code it.pc := ⟨_, hpath, arrive_pc, hpc⟩
    split at h
    · rename_i hni
      exact absurd hins hni
    · split at h
      · rename_i hsz
        exact absurd hsz (hv.c1 it.pc hre)
      · obtain ⟨s1, o1, e1, hen, hc1, hent1, hreach1, m1, m2, m3⟩ :=
          enter_complete hv hc hpc hp (by omega)
        split at h
        · rename_i heq
          rw [hen] at heq
          cases heq
        · rename_i s1' o1' e1' heq
          rw [hen] at heq
          have heq' : (s1, o1, e1) = (s1', o1', e1') := Option.some.inj heq
          simp only [Prod.mk.injEq] at heq'
          obtain ⟨hs, ho, he⟩ := heq'
          rw [← hs, ← ho, ← he] at h
          split at h
          · rename_i o e hvis
            obtain ⟨hent2, hreach2⟩ := hc1.marks it.pc o e hvis
            obtain ⟨hoo, hee⟩ := reach_unique hv hent2 hreach2 hent1 hreach1 hpc
            split at h
            · exact ⟨s1, h.symm, cinv_discharge hc1, by omega, by omega, m3⟩
            · rename_i hne
              exact absurd ⟨hoo, hee⟩ hne
          · rename_i hvis
            have hinv1 : Inv code limit s1 [] [it] := (enter_inv hinv hitI.ent hpc hen).1
            obtain ⟨s', hs', hci, hphi, hwt, hpl⟩ :=
              visit_complete hv hinv1 hc1 hvis hpc hent1 hreach1 m3 (by omega) h
            exact ⟨s', hs', hci, by omega, by omega, hpl⟩

/-- In valid code the traversal is never rejected, and its budget is
enough. -/
theorem run_complete (hv : Valid code limit) : ∀ (fuel : Nat) (s : Notes),
    Inv code limit s [] [] → CInv code s [] [] →
    (∀ d, code.size ≤ d → s.pending d = []) →
    phi code.size s ≤ fuel →
    phi code.size s + waiting code.size s ≤ 3 * code.size + 1 →
    ∃ s', run code limit (budget code) fuel s = some s' ∧ CInv code s' [] [] := by
  intro fuel
  induction fuel with
  | zero =>
    intro s hinv hc hp hf hsum
    cases hw : s.work with
    | nil =>
      refine ⟨s, ?_, hc⟩
      rw [run]
      simp only [hw]
    | cons item work =>
      have h1 : phi code.size s = phi code.size { s with work := work } + 1 + 0 :=
        phi_of (k := 1) (j := 0) (by rw [hw]; rfl) rfl rfl
      omega
  | succ n ih =>
    intro s hinv hc hp hf hsum
    cases hw : s.work with
    | nil =>
      refine ⟨s, ?_, hc⟩
      rw [run]
      simp only [hw]
    | cons item work =>
      have h1 : phi code.size s = phi code.size { s with work := work } + 1 + 0 :=
        phi_of (k := 1) (j := 0) (by rw [hw]; rfl) rfl rfl
      have hwt : waiting code.size { s with work := work } = waiting code.size s := rfl
      have hbud : budget code = 8 * (code.size + 2) := rfl
      have hinv0 := inv_pop hinv hw
      obtain ⟨s2, hs2, hc2, hphi2, hsum2, hp2⟩ :=
        step_complete hv hinv0 (cinv_pop hc hw) hp (by omega) rfl
      obtain ⟨s', hr, hc'⟩ := ih s2 (step_inv hinv0 hs2) hc2 hp2 (by omega) (by omega)
      refine ⟨s', ?_, hc'⟩
      rw [run]
      simp only [hw, hs2]
      exact hr

end Ref
end EIP8337
