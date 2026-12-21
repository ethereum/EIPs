import EIP8337.SoundEnter

/-!
# Soundness: visiting an instruction keeps the invariant
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

theorem raise_spec {s s' : Notes} {entry : Nat} {need : Int}
    (h : raise limit s entry need = some s') :
    ∃ t : Table Nat, s' = { s with inputs := t } ∧ (∀ e, s.inputs e ≤ t e)
      ∧ need ≤ (t entry : Int) ∧ (∀ e, t e ≤ limit ∨ t e = s.inputs e)
      ∧ (∀ e, t e ≠ s.inputs e → e = entry) := by
  unfold raise at h
  split at h
  · rename_i hgt
    split at h
    · cases h
    · rename_i hle
      have hs := Option.some.inj h
      have hnn : (need.toNat : Int) = need := Int.toNat_of_nonneg (by omega)
      refine ⟨put s.inputs entry need.toNat, hs.symm, ?_, ?_, ?_, ?_⟩
      · intro e
        by_cases he : e = entry
        · rw [he, put_same]
          omega
        · rw [put_other _ _ he]
          exact Nat.le_refl _
      · rw [put_same]
        omega
      · intro e
        by_cases he : e = entry
        · left
          rw [he, put_same]
          omega
        · right
          exact put_other _ _ he
      · intro e hne
        apply Classical.byContradiction
        intro he
        exact hne (put_other _ _ he)
  · rename_i hle
    have hs := Option.some.inj h
    exact ⟨s.inputs, hs.symm, fun _ => Nat.le_refl _, by omega, fun _ => Or.inr rfl,
      fun _ hne => absurd rfl hne⟩

/-- The arrival in hand has been dealt with. -/
theorem inv_discharge {s : Notes} {it : Item} (hinv : Inv code limit s [] [it])
    (hest : Est code s [] it.pc it.offset it.entry) : Inv code limit s [] [] :=
  inv_regrow hinv
    (grows_simple (fun _ _ h => h) rfl (fun _ => Nat.le_refl _) (fun _ _ h => h)
      (fun _ _ h => h) (fun _ h => h) (fun _ h => Or.inl h) (fun _ h => h)
      (fun _ _ h => h) (fun _ _ h => h) (fun _ h => h)
      (fun x hx => by
        rcases List.mem_append.mp hx with h | h
        · rw [List.mem_singleton.mp h]
          exact Or.inr hest
        · exact Or.inl h))
    (fun _ h => List.mem_append_right _ h)

/-- The invariant after a first visit, from what the visit did to the
notes: the mark, and whatever else it added. -/
theorem visit_core {s s' : Notes} {T' : Todo} {it : Item} {offset : Int} {entry : Nat}
    (hinv : Inv code limit s [] [it])
    (hvis : s.visited it.pc = none)
    (harr : Arr code s it offset entry)
    (hv' : s'.visited = put s.visited it.pc (some (offset, entry)))
    (hnet : s'.net = s.net) (hep : s'.enterParents = s.enterParents)
    (hjc : s'.jumpChildren = s.jumpChildren)
    (hret : ∀ e, s.returning e = true → s'.returning e = true)
    (hinp : ∀ e, s.inputs e ≤ s'.inputs e) (hlim : ∀ e, s'.inputs e ≤ limit)
    (hinpLt : ∀ e, s'.inputs e ≠ 0 → e < code.size)
    (hpar : ∀ j x, x ∈ s.parents j → x ∈ s'.parents j)
    (hparLt : ∀ j p d, (p, d) ∈ s'.parents j → p < code.size)
    (hr1 : ∀ pc, s.required pc = 1 → s'.required pc = 1 ∨ s'.required pc = 2)
    (hr2 : ∀ pc, s.required pc = 2 → s'.required pc = 2)
    (hrle : ∀ pc, s'.required pc ≤ 2)
    (hreq : ∀ pc m, s.visited pc = some m →
      (s'.required pc = 1 → opAt code pc = JUMPDEST ∨ opAt code pc = CALLDEST)
      ∧ (s'.required pc = 2 → opAt code pc = CALLDEST))
    (hpd : ∀ d x, x ∈ s.pending d → x ∈ s'.pending d)
    (hpdNew : ∀ d r o c, (r, o, c) ∈ s'.pending d →
      (r, o, c) ∈ s.pending d ∨ (destination code r = none ∧ c < code.size))
    (hwork : ∀ x, x ∈ s.work → x ∈ s'.work)
    (hitems : ∀ x, x ∈ s'.work → x ∈ s.work ∨ ItemOK code s' x)
    (hmark : MarkOK code s' T' [] it.pc offset entry) :
    Inv code limit s' T' [] := by
  have hvisM : ∀ pc m, s.visited pc = some m → s'.visited pc = some m := by
    intro pc m h
    have hne : pc ≠ it.pc := by
      intro he
      rw [he, hvis] at h
      cases h
    rw [hv', put_other _ _ hne]
    exact h
  have hjc' : ∀ e j, j ∈ s.jumpChildren e → j ∈ s'.jumpChildren e := by
    intro e j h
    rw [hjc]
    exact h
  have hep' : ∀ j x, x ∈ s.enterParents j → x ∈ s'.enterParents j := by
    intro j x h
    rw [hep]
    exact h
  have hT : ∀ x, x ∈ ([] : Todo) → x ∈ T' := fun _ h => by cases h
  have hvpc : s'.visited it.pc = some (offset, entry) := by rw [hv', put_same]
  have hest : Est code s' T' it.pc it.offset it.entry := by
    rcases harr with ⟨hc, ho, he⟩ | ⟨hc, ho, he, hl⟩
    · exact Or.inr (Or.inl ⟨hc, by rw [hvpc, ho, he]⟩)
    · exact Or.inr (Or.inr ⟨hc, by rw [hvpc, ho, he], linkRec_simple hnet hpar hjc' hep' hT hl⟩)
  have g : Grows code s [] [it] s' T' [] :=
    grows_simple hvisM hnet hinp hpar hjc' hret hr1 hr2 hep' hpd hT
      (fun x hx => by
        rcases List.mem_append.mp hx with h | h
        · rw [List.mem_singleton.mp h]
          exact Or.inr hest
        · exact Or.inl (hwork x h))
  exact inv_transfer hinv g
    (fun pc o e h => by
      by_cases hp : pc = it.pc
      · rw [hp, hvpc] at h
        have h2 : (offset, entry) = (o, e) := Option.some.inj h
        have ho : offset = o := congrArg Prod.fst h2
        have he : entry = e := congrArg Prod.snd h2
        rw [hp, ← ho, ← he]
        exact Or.inr hmark
      · rw [hv', put_other _ _ hp] at h
        exact Or.inl h)
    hreq
    (fun x hx => by
      rcases hitems x hx with h | h
      · exact Or.inl (List.mem_append_right _ h)
      · exact Or.inr h)
    (fun d r o c h => by
      rcases hpdNew d r o c h with h | h
      · exact Or.inl ⟨d, h⟩
      · exact Or.inr h)
    hlim hinpLt hparLt hrle

end Ref
end EIP8337
