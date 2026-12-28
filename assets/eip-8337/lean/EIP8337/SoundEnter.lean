import EIP8337.SoundResolve

/-!
# Soundness: arriving at an instruction keeps the invariant
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

theorem mem_put_append_old {α : Type} {t : Table (List α)} {k j : Nat} {y x : α}
    (h : x ∈ t j) : x ∈ put t k (t k ++ [y]) j := by
  by_cases hjk : j = k
  · rw [hjk, put_same]
    rw [hjk] at h
    exact List.mem_append_left _ h
  · rw [put_other _ _ hjk]
    exact h

theorem mem_put_append_new {α : Type} {t : Table (List α)} {k : Nat} {y : α} :
    y ∈ put t k (t k ++ [y]) k := by
  rw [put_same]
  exact List.mem_append_right _ (List.mem_singleton.mpr rfl)

theorem mem_put_append_cases {α : Type} {t : Table (List α)} {k j : Nat} {y x : α}
    (h : x ∈ put t k (t k ++ [y]) j) : x ∈ t j ∨ (j = k ∧ x = y) := by
  by_cases hjk : j = k
  · rw [hjk, put_same] at h
    rcases List.mem_append.mp h with h | h
    · exact Or.inl (by rw [hjk]; exact h)
    · exact Or.inr ⟨hjk, List.mem_singleton.mp h⟩
  · rw [put_other _ _ hjk] at h
    exact Or.inl h

theorem netLink_simple {s s' : Notes} {T T' : Todo} (hnet : s'.net = s.net)
    (hep : ∀ j x, x ∈ s.enterParents j → x ∈ s'.enterParents j)
    (hT : ∀ x, x ∈ T → x ∈ T') {e j : Nat} {d : Int}
    (h : NetLink s T e j d) : NetLink s' T' e j d := by
  unfold NetLink at h ⊢
  rw [hnet]
  cases hj : s.net j with
  | none =>
    simp only [hj] at h ⊢
    exact hep _ _ h
  | some w =>
    simp only [hj] at h ⊢
    exact h.imp id (hT _)

theorem linkRec_simple {s s' : Notes} {T T' : Todo} (hnet : s'.net = s.net)
    (hpar : ∀ j x, x ∈ s.parents j → x ∈ s'.parents j)
    (hjc : ∀ e j, j ∈ s.jumpChildren e → j ∈ s'.jumpChildren e)
    (hep : ∀ j x, x ∈ s.enterParents j → x ∈ s'.enterParents j)
    (hT : ∀ x, x ∈ T → x ∈ T') {e j : Nat} {d : Int}
    (h : LinkRec s T e j d) : LinkRec s' T' e j d := by
  rcases h with h | ⟨h1, h2, h3⟩
  · exact Or.inl h
  · exact Or.inr ⟨hpar _ _ h1, hjc _ _ h2, netLink_simple hnet hep hT h3⟩

/-- `Grows`, for a step that records no net. -/
theorem grows_simple {s s' : Notes} {T T' : Todo} {X X' : List Item}
    (hvis : ∀ pc m, s.visited pc = some m → s'.visited pc = some m)
    (hnet : s'.net = s.net)
    (hinp : ∀ e, s.inputs e ≤ s'.inputs e)
    (hpar : ∀ j x, x ∈ s.parents j → x ∈ s'.parents j)
    (hjc : ∀ e j, j ∈ s.jumpChildren e → j ∈ s'.jumpChildren e)
    (hret : ∀ e, s.returning e = true → s'.returning e = true)
    (hr1 : ∀ pc, s.required pc = 1 → s'.required pc = 1 ∨ s'.required pc = 2)
    (hr2 : ∀ pc, s.required pc = 2 → s'.required pc = 2)
    (hep : ∀ j x, x ∈ s.enterParents j → x ∈ s'.enterParents j)
    (hpd : ∀ d x, x ∈ s.pending d → x ∈ s'.pending d)
    (hT : ∀ x, x ∈ T → x ∈ T')
    (hwork : ∀ x, x ∈ X ++ s.work →
      x ∈ X' ++ s'.work ∨ Est code s' T' x.pc x.offset x.entry) :
    Grows code s T X s' T' X' where
  visited := hvis
  net := fun e v h => by rw [hnet]; exact h
  inputs := hinp
  parents := hpar
  jumpChildren := hjc
  returning := hret
  req1 := hr1
  req2 := hr2
  netLink := fun _ _ _ h => netLink_simple hnet hep hT h
  owed := fun j o e h => by
    obtain ⟨x, hm, h1, h2, h3⟩ := h
    rcases hwork x hm with h | h
    · exact Or.inr ⟨x, h, h1, h2, h3⟩
    · rw [← h1, ← h2, ← h3]
      exact Or.inl h
  pending := fun d _ _ _ h hn => Or.inl ⟨by rw [hnet]; exact hn, hpd _ _ h⟩
  todo := fun _ _ h => Or.inr (hT _ h)

/-- How an arrival stands once `enter` has dealt with it: as it came,
or at offset 0 in the subroutine it begins, with the link recorded. -/
def Arr (code : Code) (s : Notes) (it : Item) (offset : Int) (entry : Nat) : Prop :=
  (opAt code it.pc ≠ CALLDEST ∧ offset = it.offset ∧ entry = it.entry)
  ∨ (opAt code it.pc = CALLDEST ∧ offset = 0 ∧ entry = it.pc
      ∧ LinkRec s [] it.entry it.pc it.offset)

theorem est_of_arr {s : Notes} {it : Item} {offset : Int} {entry : Nat}
    (hv : s.visited it.pc = some (offset, entry)) (harr : Arr code s it offset entry) :
    Est code s [] it.pc it.offset it.entry := by
  rcases harr with ⟨hc, ho, he⟩ | ⟨hc, ho, he, hl⟩
  · exact Or.inr (Or.inl ⟨hc, by rw [hv, ho, he]⟩)
  · exact Or.inr (Or.inr ⟨hc, by rw [hv, ho, he], hl⟩)

theorem link_grows {s : Notes} {X : List Item} {pc : Nat} {offset : Int} {entry : Nat} :
    Grows code s [] X (link s pc offset entry) [] X :=
  grows_simple (fun _ _ h => h) rfl (fun _ => Nat.le_refl _)
    (fun _ _ h => mem_put_append_old h) (fun _ _ h => mem_put_append_old h)
    (fun _ h => h) (fun _ h => Or.inl h) (fun _ h => h) (fun _ _ h => h)
    (fun _ _ h => h) (fun _ h => h) (fun _ h => Or.inl h)

theorem link_inv {s : Notes} {X : List Item} {pc : Nat} {offset : Int} {entry : Nat}
    (hinv : Inv code limit s [] X) (hent : entry < code.size) :
    Inv code limit (link s pc offset entry) [] X :=
  inv_transfer hinv link_grows (fun _ _ _ h => Or.inl h)
    (fun pc m h => ⟨(hinv.marks pc m.1 m.2 h).req1, (hinv.marks pc m.1 m.2 h).req2⟩)
    (fun _ h => Or.inl h) (fun d _ _ _ h => Or.inl ⟨d, h⟩)
    hinv.lim hinv.inputsLt
    (fun j p d h => by
      rcases mem_put_append_cases h with h | ⟨_, h⟩
      · exact hinv.parentsLt j p d h
      · have h1 : p = entry := congrArg Prod.fst h
        rw [h1]
        exact hent)
    hinv.reqLe

/-- Arriving keeps the invariant, and the arrival stands as `Arr` says. -/
theorem enter_inv {s s1 : Notes} {it : Item} {o1 : Int} {e1 : Nat} {fuel : Nat}
    (hinv : Inv code limit s [] [it]) (hent : it.entry < code.size)
    (hpc : it.pc < code.size)
    (h : enter fuel s it.pc it.offset it.entry (opAt code it.pc) = some (s1, o1, e1)) :
    Inv code limit s1 [] [it] ∧ Arr code s1 it o1 e1 ∧ e1 < code.size := by
  unfold enter at h
  split at h
  · rename_i hc
    have hI := link_inv (pc := it.pc) (offset := it.offset) hinv hent
    simp only at h
    split at h
    · rename_i v hv
      split at h
      · cases h
      · rename_i s2 hr
        have h' : s2 = s1 ∧ (0 : Int) = o1 ∧ it.pc = e1 := by simpa using h
        obtain ⟨h1, h2, h3⟩ := h'
        rw [← h1, ← h2, ← h3]
        have g0 : Grows code (link s it.pc it.offset it.entry) [] [it]
            (link s it.pc it.offset it.entry) [(it.entry, it.offset + v)] [it] :=
          grows_simple (fun _ _ h => h) rfl (fun _ => Nat.le_refl _) (fun _ _ h => h)
            (fun _ _ h => h) (fun _ h => h) (fun _ h => Or.inl h) (fun _ h => h)
            (fun _ _ h => h) (fun _ _ h => h) (fun _ h => by cases h) (fun _ h => Or.inl h)
        obtain ⟨hi2, g2⟩ := resolve_inv fuel _ _ s2 (inv_regrow hI g0 (fun _ h => h)) hr
        refine ⟨hi2, Or.inr ⟨hc.1, rfl, rfl, Or.inr ⟨?_, ?_, ?_⟩⟩, hpc⟩
        · exact g2.parents _ _ mem_put_append_new
        · exact g2.jumpChildren _ _ mem_put_append_new
        · have hn2 : s2.net it.pc = some v := g2.net _ _ hv
          unfold NetLink
          simp only [hn2]
          rcases g2.todo it.entry (it.offset + v) (List.mem_singleton.mpr rfl) with h | h
          · exact Or.inl h
          · cases h
    · rename_i hv
      have h' : await (link s it.pc it.offset it.entry) it.pc it.offset it.entry = s1
          ∧ (0 : Int) = o1 ∧ it.pc = e1 := by simpa using h
      obtain ⟨h1, h2, h3⟩ := h'
      rw [← h1, ← h2, ← h3]
      have g1 : Grows code (link s it.pc it.offset it.entry) [] [it]
          (await (link s it.pc it.offset it.entry) it.pc it.offset it.entry) [] [it] :=
        grows_simple (fun _ _ h => h) rfl (fun _ => Nat.le_refl _) (fun _ _ h => h)
          (fun _ _ h => h) (fun _ h => h) (fun _ h => Or.inl h) (fun _ h => h)
          (fun _ _ h => mem_put_append_old h) (fun _ _ h => h) (fun _ h => h)
          (fun _ h => Or.inl h)
      refine ⟨?_, Or.inr ⟨hc.1, rfl, rfl, Or.inr ⟨mem_put_append_new, mem_put_append_new, ?_⟩⟩, hpc⟩
      · exact inv_transfer hI g1 (fun _ _ _ h => Or.inl h)
          (fun pc m h => ⟨(hI.marks pc m.1 m.2 h).req1, (hI.marks pc m.1 m.2 h).req2⟩)
          (fun _ h => Or.inl h) (fun d _ _ _ h => Or.inl ⟨d, h⟩)
          hI.lim hI.inputsLt hI.parentsLt hI.reqLe
      · unfold NetLink
        have hn : (await (link s it.pc it.offset it.entry) it.pc it.offset it.entry).net it.pc
            = none := hv
        simp only [hn]
        exact mem_put_append_new
  · rename_i hc
    have h' : s = s1 ∧ it.offset = o1 ∧ it.entry = e1 := by simpa using h
    obtain ⟨h1, h2, h3⟩ := h'
    rw [← h1, ← h2, ← h3]
    refine ⟨hinv, ?_, hent⟩
    by_cases hcd : opAt code it.pc = CALLDEST
    · have h4 : it.entry = it.pc ∧ it.offset = 0 := by
        constructor
        · apply Classical.byContradiction
          intro hne
          exact hc ⟨hcd, Or.inl hne⟩
        · apply Classical.byContradiction
          intro hne
          exact hc ⟨hcd, Or.inr hne⟩
      exact Or.inr ⟨hcd, h4.2, h4.1, Or.inl h4⟩
    · exact Or.inl ⟨hcd, rfl, rfl⟩

end Ref
end EIP8337
