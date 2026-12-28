import EIP8337.SoundInv

/-!
# Soundness: settling a net keeps the invariant
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat} {X : List Item}

theorem setNet_net (s : Notes) (e : Nat) (v : Int) :
    (setNet s e v).net = put s.net e (some v) := rfl

theorem setNet_pending (s : Notes) (e : Nat) (v : Int) :
    (setNet s e v).pending = put s.pending e [] := rfl

theorem setNet_work (s : Notes) (e : Nat) (v : Int) :
    (setNet s e v).work
      = ((s.pending e).map fun p =>
          ({ pc := p.1, offset := p.2.1 + v, entry := p.2.2, push := none } : Item)).reverse
        ++ s.work := rfl

/-- The invariant over the same notes, with less to do or less in hand. -/
theorem inv_regrow {s : Notes} {T T' : Todo} {X' : List Item}
    (hinv : Inv code limit s T X) (g : Grows code s T X s T' X')
    (hX : ∀ it, it ∈ X' ++ s.work → it ∈ X ++ s.work) : Inv code limit s T' X' :=
  inv_transfer hinv g (fun _ _ _ h => Or.inl h)
    (fun pc m h => ⟨(hinv.marks pc m.1 m.2 h).req1, (hinv.marks pc m.1 m.2 h).req2⟩)
    (fun it h => Or.inl (hX it h)) (fun d _ _ _ h => Or.inl ⟨d, h⟩)
    hinv.lim hinv.inputsLt hinv.parentsLt hinv.reqLe

/-- A todo whose net is already recorded is done. -/
theorem grows_drop_todo {s : Notes} {e : Nat} {v : Int} {rest : Todo}
    (hn : s.net e = some v) : Grows code s ((e, v) :: rest) X s rest X where
  visited := fun _ _ h => h
  net := fun _ _ h => h
  inputs := fun _ => Nat.le_refl _
  parents := fun _ _ h => h
  jumpChildren := fun _ _ h => h
  returning := fun _ h => h
  req1 := fun _ h => Or.inl h
  req2 := fun _ h => h
  netLink := fun e1 j d h => by
    unfold NetLink at h ⊢
    cases hj : s.net j with
    | none =>
      simp only [hj] at h ⊢
      exact h
    | some w =>
      simp only [hj] at h ⊢
      rcases h with h | h
      · exact Or.inl h
      · rcases List.mem_cons.mp h with h | h
        · have h1 : e1 = e := congrArg Prod.fst h
          have h2 : d + w = v := congrArg Prod.snd h
          exact Or.inl (by rw [h1, h2]; exact hn)
        · exact Or.inr h
  owed := fun _ _ _ h => Or.inr h
  pending := fun _ _ _ _ h hn' => Or.inl ⟨hn', h⟩
  todo := fun e' v' h => by
    rcases List.mem_cons.mp h with h | h
    · have h1 : e' = e := congrArg Prod.fst h
      have h2 : v' = v := congrArg Prod.snd h
      exact Or.inl (by rw [h1, h2]; exact hn)
    · exact Or.inr h

/-- Recording a net that was not known. -/
theorem setNet_grows {s : Notes} {e : Nat} {v : Int} {rest : Todo} (hn : s.net e = none) :
    Grows code s ((e, v) :: rest) X (setNet s e v) (settle s e v ++ rest) X where
  visited := fun _ _ h => h
  net := fun e' v' h => by
    have hne : e' ≠ e := by
      intro he
      rw [he, hn] at h
      cases h
    rw [setNet_net, put_other _ _ hne]
    exact h
  inputs := fun _ => Nat.le_refl _
  parents := fun _ _ h => h
  jumpChildren := fun _ _ h => h
  returning := fun _ h => h
  req1 := fun _ h => Or.inl h
  req2 := fun _ h => h
  netLink := fun e1 j d h => by
    unfold NetLink at h ⊢
    rw [setNet_net]
    by_cases hje : j = e
    · rw [hje] at h ⊢
      simp only [hn] at h
      simp only [put_same]
      exact Or.inr (List.mem_append_left _
        (List.mem_reverse.mpr (List.mem_map.mpr ⟨(e1, d), h, rfl⟩)))
    · rw [put_other _ _ hje]
      cases hj : s.net j with
      | none =>
        simp only [hj] at h ⊢
        exact h
      | some w =>
        simp only [hj] at h ⊢
        rcases h with h | h
        · have hne : e1 ≠ e := by
            intro he
            rw [he, hn] at h
            cases h
          rw [put_other _ _ hne]
          exact Or.inl h
        · rcases List.mem_cons.mp h with h | h
          · have h1 : e1 = e := congrArg Prod.fst h
            have h2 : d + w = v := congrArg Prod.snd h
            rw [h1, put_same, h2]
            exact Or.inl rfl
          · exact Or.inr (List.mem_append_right _ h)
  owed := fun j o e' h => by
    obtain ⟨it, hm, h1, h2, h3⟩ := h
    refine Or.inr ⟨it, ?_, h1, h2, h3⟩
    rcases List.mem_append.mp hm with h | h
    · exact List.mem_append_left _ h
    · rw [setNet_work]
      exact List.mem_append_right _ (List.mem_append_right _ h)
  pending := fun d r o c h hnd => by
    by_cases hde : d = e
    · rw [hde] at h ⊢
      refine Or.inr ⟨v, by rw [setNet_net, put_same], Or.inr ⟨⟨r, o + v, c, none⟩, ?_, rfl, rfl, rfl⟩⟩
      rw [setNet_work]
      exact List.mem_append_right _ (List.mem_append_left _
        (List.mem_reverse.mpr (List.mem_map.mpr ⟨(r, o, c), h, rfl⟩)))
    · refine Or.inl ⟨?_, ?_⟩
      · rw [setNet_net, put_other _ _ hde]
        exact hnd
      · rw [setNet_pending, put_other _ _ hde]
        exact h
  todo := fun e' v' h => by
    rcases List.mem_cons.mp h with h | h
    · have h1 : e' = e := congrArg Prod.fst h
      have h2 : v' = v := congrArg Prod.snd h
      rw [h1, h2, setNet_net, put_same]
      exact Or.inl rfl
    · exact Or.inr (List.mem_append_right _ h)

theorem setNet_inv {s : Notes} {e : Nat} {v : Int} {rest : Todo}
    (hinv : Inv code limit s ((e, v) :: rest) X) (hn : s.net e = none) :
    Inv code limit (setNet s e v) (settle s e v ++ rest) X :=
  inv_transfer hinv (setNet_grows hn) (fun _ _ _ h => Or.inl h)
    (fun pc m h => ⟨(hinv.marks pc m.1 m.2 h).req1, (hinv.marks pc m.1 m.2 h).req2⟩)
    (fun it h => by
      rcases List.mem_append.mp h with h | h
      · exact Or.inl (List.mem_append_left _ h)
      · rw [setNet_work] at h
        rcases List.mem_append.mp h with h | h
        · obtain ⟨p, hp, hit⟩ := List.mem_map.mp (List.mem_reverse.mp h)
          have hpd := hinv.pend e p.1 p.2.1 p.2.2 hp
          rw [← hit]
          exact Or.inr ⟨hpd.2, Or.inl hpd.1.symm⟩
        · exact Or.inl (List.mem_append_right _ h))
    (fun d r o c h => by
      rw [setNet_pending] at h
      by_cases hde : d = e
      · rw [hde, put_same] at h
        cases h
      · rw [put_other _ _ hde] at h
        exact Or.inl ⟨d, h⟩)
    hinv.lim hinv.inputsLt hinv.parentsLt hinv.reqLe

/-- Settling nets keeps the invariant, and leaves nothing to do. -/
theorem resolve_inv : ∀ (fuel : Nat) (s : Notes) (T : Todo) (s' : Notes),
    Inv code limit s T X → resolve fuel s T = some s' →
    Inv code limit s' [] X ∧ Grows code s T X s' [] X
  | _, s, [], s', hinv, hres => by
    have h : s = s' := by simpa [resolve] using hres
    rw [← h]
    exact ⟨hinv, Grows.refl⟩
  | 0, s, (e, v) :: rest, s', _, hres => by
    simp [resolve] at hres
  | fuel + 1, s, (e, v) :: rest, s', hinv, hres => by
    simp only [resolve] at hres
    cases hn : s.net e with
    | some w =>
      simp only [hn] at hres
      by_cases hwv : w = v
      · simp only [hwv, ↓reduceIte] at hres
        have hn' : s.net e = some v := by rw [hn, hwv]
        have g0 : Grows code s ((e, v) :: rest) X s rest X := grows_drop_todo hn'
        obtain ⟨hi, g⟩ := resolve_inv fuel s rest s' (inv_regrow hinv g0 (fun _ h => h)) hres
        exact ⟨hi, g0.trans g⟩
      · simp [hwv] at hres
    | none =>
      simp only [hn] at hres
      obtain ⟨hi, g⟩ := resolve_inv fuel _ _ s' (setNet_inv hinv hn) hres
      exact ⟨hi, (setNet_grows hn).trans g⟩

end Ref
end EIP8337
