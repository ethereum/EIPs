import EIP8337.CompleteSums

/-!
# Completeness: arriving at an instruction
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- In valid code, arriving at an instruction is never rejected.  The
arrival then stands at an entry that a path arrives at, and control
reaches the instruction from every such arrival. -/
theorem enter_complete (hv : Valid code limit) {s : Notes} {it : Item}
    (hc : CInv code s [] [it]) (hpc : it.pc < code.size)
    (hp : ∀ d, code.size ≤ d → s.pending d = [])
    (hb : 1 + code.size + waiting code.size s ≤ budget code) :
    ∃ s1 o1 e1,
      enter (budget code) s it.pc it.offset it.entry (opAt code it.pc) = some (s1, o1, e1)
      ∧ CInv code s1 [] [it] ∧ Ent code e1 ∧ Reach code e1 it.pc o1
      ∧ phi code.size s1 = phi code.size s
      ∧ waiting code.size s1 ≤ waiting code.size s + 1
      ∧ (∀ d, code.size ≤ d → s1.pending d = []) := by
  have hit := hc.items it (List.mem_append_left _ (List.mem_singleton.mpr rfl))
  by_cases hcond : opAt code it.pc = CALLDEST ∧ (it.entry ≠ it.pc ∨ it.offset ≠ 0)
  · have hl : LinkW code it.entry it.pc it.offset := linkW_of_pre hcond.1 hit.pre
    have hcL : CInv code (link s it.pc it.offset it.entry) [] [it] :=
      { hc with
        parents := fun j p d h => by
          rcases mem_put_append_cases h with h1 | ⟨hj, h1⟩
          · exact hc.parents j p d h1
          · have hp' : p = it.entry := congrArg Prod.fst h1
            have hd' : d = it.offset := congrArg Prod.snd h1
            rw [hj, hp', hd']
            exact ⟨parW_of_linkW hl, hit.ent⟩
        jc := fun e c h => by
          rcases mem_put_append_cases h with h1 | ⟨he, h1⟩
          · exact hc.jc e c h1
          · rw [he, h1]
            exact ⟨it.offset, hl⟩ }
    cases hn : (link s it.pc it.offset it.entry).net it.pc with
    | some v =>
      have hn' : s.net it.pc = some v := hn
      have hcT : CInv code (link s it.pc it.offset it.entry) [(it.entry, it.offset + v)] [it] :=
        { hcL with
          todo := fun e' v' h => by
            have h1 : (e', v') = (it.entry, it.offset + v) := List.mem_singleton.mp h
            have h2 : e' = it.entry := congrArg Prod.fst h1
            have h3 : v' = it.offset + v := congrArg Prod.snd h1
            rw [h2, h3]
            exact ⟨hit.ent, retW_link hl (hc.nets it.pc v hn').2⟩ }
      have hpsi : psi code.size (link s it.pc it.offset it.entry) [(it.entry, it.offset + v)]
          ≤ budget code :=
        Nat.le_trans (psi_single_le code.size (link s it.pc it.offset it.entry) _) hb
      obtain ⟨s2, hr, hc2⟩ := resolve_complete hv (budget code)
        (link s it.pc it.offset it.entry) [(it.entry, it.offset + v)] hpsi hcT
      obtain ⟨m1, m2, m3⟩ := resolve_measure (n := code.size) (budget code)
        (link s it.pc it.offset it.entry) _ s2 hr hp
      refine ⟨s2, 0, it.pc, ?_, hc2, ent_of_linkW hl hit.ent, reach_self, m1, ?_, m3⟩
      · unfold enter
        rw [ite_eq_left hcond]
        simp only [hn, hr]
      · rw [m2]
        exact Nat.le_succ _
    | none =>
      refine ⟨await (link s it.pc it.offset it.entry) it.pc it.offset it.entry, 0, it.pc, ?_, ?_,
        ent_of_linkW hl hit.ent, reach_self, rfl, ?_, hp⟩
      · unfold enter
        rw [ite_eq_left hcond]
        simp only [hn]
      · exact
          { hcL with
            enterP := fun j p d h => by
              rcases mem_put_append_cases h with h1 | ⟨hj, h1⟩
              · exact hc.enterP j p d h1
              · have hp' : p = it.entry := congrArg Prod.fst h1
                have hd' : d = it.offset := congrArg Prod.snd h1
                rw [hj, hp', hd']
                exact ⟨hl, hit.ent⟩ }
      · show sumTo code.size (fun j => (put s.enterParents it.pc
            (s.enterParents it.pc ++ [(it.entry, it.offset)]) j).length)
          ≤ sumTo code.size (fun j => (s.enterParents j).length) + 1
        exact Nat.le_of_eq (sumTo_put_append code.size _ _ hpc)
  · refine ⟨s, it.offset, it.entry, ?_, hc, hit.ent, ?_, rfl, Nat.le_succ _, hp⟩
    · unfold enter
      rw [ite_eq_right hcond]
    · by_cases hcd : opAt code it.pc = CALLDEST
      · have h4 : it.entry = it.pc ∧ it.offset = 0 := by
          constructor
          · apply Classical.byContradiction
            intro hne
            exact hcond ⟨hcd, Or.inl hne⟩
          · apply Classical.byContradiction
            intro hne
            exact hcond ⟨hcd, Or.inr hne⟩
        rw [h4.1, h4.2]
        exact reach_self
      · exact reach_of_pre hcd hit.pre

end Ref
end EIP8337
