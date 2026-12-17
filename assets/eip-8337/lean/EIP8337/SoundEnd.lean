import EIP8337.SoundRun

/-!
# Soundness: the start, the top-level entries, and the demands
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- The invariant holds before the traversal. -/
theorem inv_init (hne : code.size ≠ 0) : Inv code limit Notes.init [] [] where
  marks := fun pc o e h => absurd h (by simp [Notes.init])
  items := fun it h => by
    have h1 : it = { pc := 0, offset := 0, entry := 0, push := none } :=
      List.mem_singleton.mp h
    rw [h1]
    exact ⟨by show 0 < code.size; omega, Or.inl (destination_zero code).symm⟩
  pend := fun d r o c h => by
    have h1 : (r, o, c) ∈ ([] : List (Nat × Int × Nat)) := h
    cases h1
  start := Or.inr ⟨{ pc := 0, offset := 0, entry := 0, push := none },
    List.mem_singleton.mpr rfl, rfl, rfl, rfl⟩
  lim := fun _ => Nat.zero_le _
  inputsLt := fun _ h => absurd rfl h
  parentsLt := fun j p d h => by
    have h1 : (p, d) ∈ ([] : List (Nat × Int)) := h
    cases h1
  reqLe := fun _ => Nat.zero_le _

/-! ## The top-level entries -/

theorem topFold (L : List Nat) : ∀ (acc : Table Bool × List Nat),
    (∀ x, acc.1 x = true → (L.foldl topStep acc).1 x = true)
    ∧ (∀ c, c ∈ L → (L.foldl topStep acc).1 c = true)
    ∧ (∀ y, y ∈ acc.2 → y ∈ (L.foldl topStep acc).2)
    ∧ (∀ x, (L.foldl topStep acc).1 x = true → acc.1 x = true ∨ x ∈ (L.foldl topStep acc).2) := by
  induction L with
  | nil =>
    intro acc
    refine ⟨fun _ h => h, ?_, fun _ h => h, fun _ h => Or.inl h⟩
    intro c hc
    cases hc
  | cons c L ih =>
    intro acc
    rw [List.foldl_cons]
    obtain ⟨ha, hb, hc, hd⟩ := ih (topStep acc c)
    have h1 : ∀ x, acc.1 x = true → (topStep acc c).1 x = true := by
      intro x hx
      unfold topStep
      split
      · exact hx
      · show put acc.1 c true x = true
        by_cases hxc : x = c
        · rw [hxc, put_same]
        · rw [put_other _ _ hxc]
          exact hx
    have h2 : (topStep acc c).1 c = true := by
      unfold topStep
      split
      · rename_i h
        exact h
      · exact put_same _ _ _
    have h3 : ∀ y, y ∈ acc.2 → y ∈ (topStep acc c).2 := by
      intro y hy
      unfold topStep
      split
      · exact hy
      · exact List.mem_cons_of_mem _ hy
    have h4 : ∀ x, (topStep acc c).1 x = true → acc.1 x = true ∨ x ∈ (topStep acc c).2 := by
      intro x hx
      unfold topStep at hx ⊢
      split at hx
      · rename_i h
        simp only [h, ↓reduceIte]
        exact Or.inl hx
      · rename_i h
        simp only [h]
        have hx' : put acc.1 c true x = true := hx
        by_cases hxc : x = c
        · exact Or.inr (by rw [hxc]; exact List.mem_cons.mpr (Or.inl rfl))
        · rw [put_other _ _ hxc] at hx'
          exact Or.inl hx'
    refine ⟨fun x hx => ha x (h1 x hx), ?_, fun y hy => hc y (h3 y hy), ?_⟩
    · intro c' hc'
      rcases List.mem_cons.mp hc' with h | h
      · rw [h]
        exact ha c h2
      · exact hb c' h
    · intro x hx
      rcases hd x hx with h | h
      · rcases h4 x h with h' | h'
        · exact Or.inl h'
        · exact Or.inr (hc x h')
      · exact Or.inr h

/-- The top-level entries are closed under jumps and falls. -/
theorem topLevels_closed (s : Notes) : ∀ (fuel : Nat) (todo : List Nat) (top top' : Table Bool),
    (∀ e, top e = true → e ∈ todo ∨ ∀ c, c ∈ s.jumpChildren e → top c = true) →
    topLevels s fuel todo top = some top' →
    (∀ e, top e = true → top' e = true)
    ∧ (∀ e c, top' e = true → c ∈ s.jumpChildren e → top' c = true)
  | _, [], top, top', hP, h => by
    have h1 : top = top' := by simpa [topLevels] using h
    rw [← h1]
    refine ⟨fun _ h => h, fun e c he hc => ?_⟩
    rcases hP e he with h2 | h2
    · cases h2
    · exact h2 c hc
  | 0, e :: rest, top, top', _, h => by
    simp [topLevels] at h
  | fuel + 1, e :: rest, top, top', hP, h => by
    simp only [topLevels] at h
    obtain ⟨ha, hb, hc, hd⟩ := topFold (s.jumpChildren e) (top, rest)
    obtain ⟨h1, h2⟩ := topLevels_closed s fuel _ _ top' (by
      intro x hx
      rcases hd x hx with hx' | hx'
      · rcases hP x hx' with h3 | h3
        · rcases List.mem_cons.mp h3 with h4 | h4
          · right
            intro c hcm
            rw [h4] at hcm
            exact hb c hcm
          · exact Or.inl (hc x h4)
        · right
          intro c hcm
          exact ha c (h3 c hcm)
      · exact Or.inl hx') h
    exact ⟨fun x hx => h1 x (ha x hx), h2⟩

/-! ## The demands -/

theorem demandFold_none {e : Nat} (L : List (Nat × Int)) :
    L.foldl (demandStep limit e) none = none := by
  induction L with
  | nil => rfl
  | cons p L ih =>
    rw [List.foldl_cons]
    exact ih

/-- What a pass over some of the parents of `e` does. -/
structure DStep (limit e : Nat) (L : List (Nat × Int)) (s : Notes) (added : List Nat)
    (queued : Table Bool) (s' : Notes) (added' : List Nat) (queued' : Table Bool) : Prop where
  frame : ∃ t, s' = { s with inputs := t }
  mono : ∀ x, s.inputs x ≤ s'.inputs x
  lim : (∀ x, s.inputs x ≤ limit) → ∀ x, s'.inputs x ≤ limit
  changed : ∀ x, s'.inputs x ≠ s.inputs x → x ∈ added' ∨ queued' x = true
  added : ∀ x, x ∈ added → x ∈ added'
  queuedMono : ∀ x, queued x = true → queued' x = true
  queuedNew : ∀ x, queued' x = true → queued x = true ∨ x ∈ added'
  done : s'.inputs e = s.inputs e →
    ∀ p d, (p, d) ∈ L → (s.inputs e : Int) - d ≤ (s'.inputs p : Int)

theorem demandStep_spec {e : Nat} {s s1 : Notes} {added added1 : List Nat}
    {queued queued1 : Table Bool} {p : Nat × Int}
    (h : demandStep limit e (some (s, added, queued)) p = some (s1, added1, queued1)) :
    DStep limit e [p] s added queued s1 added1 queued1 := by
  simp only [demandStep] at h
  split at h
  · rename_i hgt
    split at h
    · cases h
    · rename_i hle
      have hnn : ((((s.inputs e : Nat) : Int) - p.2).toNat : Int) = ((s.inputs e : Nat) : Int) - p.2 :=
        Int.toNat_of_nonneg (by omega)
      have hdone : ∀ (t : Table Nat), t = put s.inputs p.1 (((s.inputs e : Nat) : Int) - p.2).toNat →
          ∀ q d, (q, d) ∈ [p] → ((s.inputs e : Nat) : Int) - d ≤ ((t q : Nat) : Int) := by
        intro t ht q d hm
        have hqp : (q, d) = p := List.mem_singleton.mp hm
        have hq : q = p.1 := congrArg Prod.fst hqp
        have hd : d = p.2 := congrArg Prod.snd hqp
        rw [hq, hd, ht, put_same]
        omega
      have hmono : ∀ x, s.inputs x ≤ put s.inputs p.1 (((s.inputs e : Nat) : Int) - p.2).toNat x := by
        intro x
        by_cases hx : x = p.1
        · rw [hx, put_same]
          omega
        · rw [put_other _ _ hx]
          exact Nat.le_refl _
      have hlim : (∀ x, s.inputs x ≤ limit) →
          ∀ x, put s.inputs p.1 (((s.inputs e : Nat) : Int) - p.2).toNat x ≤ limit := by
        intro hl x
        by_cases hx : x = p.1
        · rw [hx, put_same]
          omega
        · rw [put_other _ _ hx]
          exact hl x
      have hch : ∀ x, put s.inputs p.1 (((s.inputs e : Nat) : Int) - p.2).toNat x ≠ s.inputs x →
          x = p.1 := by
        intro x hne
        apply Classical.byContradiction
        intro hx
        exact hne (put_other _ _ hx)
      split at h
      · rename_i hq
        have h' := Option.some.inj h
        simp only [Prod.mk.injEq] at h'
        obtain ⟨h1, h2, h3⟩ := h'
        rw [← h1, ← h2, ← h3]
        exact
          { frame := ⟨_, rfl⟩
            mono := hmono
            lim := hlim
            changed := fun x hne => by
              rw [hch x hne]
              exact Or.inr hq
            added := fun _ hx => hx
            queuedMono := fun _ hx => hx
            queuedNew := fun _ hx => Or.inl hx
            done := fun _ => hdone _ rfl }
      · rename_i hq
        have h' := Option.some.inj h
        simp only [Prod.mk.injEq] at h'
        obtain ⟨h1, h2, h3⟩ := h'
        rw [← h1, ← h2, ← h3]
        exact
          { frame := ⟨_, rfl⟩
            mono := hmono
            lim := hlim
            changed := fun x hne => by
              rw [hch x hne]
              exact Or.inl (List.mem_append_right _ (List.mem_singleton.mpr rfl))
            added := fun _ hx => List.mem_append_left _ hx
            queuedMono := fun x hx => by
              by_cases hxp : x = p.1
              · rw [hxp, put_same]
              · rw [put_other _ _ hxp]
                exact hx
            queuedNew := fun x hx => by
              by_cases hxp : x = p.1
              · exact Or.inr (by rw [hxp]; exact List.mem_append_right _ (List.mem_singleton.mpr rfl))
              · rw [put_other _ _ hxp] at hx
                exact Or.inl hx
            done := fun _ => hdone _ rfl }
  · rename_i hle
    have h' := Option.some.inj h
    simp only [Prod.mk.injEq] at h'
    obtain ⟨h1, h2, h3⟩ := h'
    rw [← h1, ← h2, ← h3]
    exact
      { frame := ⟨s.inputs, rfl⟩
        mono := fun _ => Nat.le_refl _
        lim := fun hl => hl
        changed := fun _ hne => absurd rfl hne
        added := fun _ hx => hx
        queuedMono := fun _ hx => hx
        queuedNew := fun _ hx => Or.inl hx
        done := fun _ q d hm => by
          have hqp : (q, d) = p := List.mem_singleton.mp hm
          have hq : q = p.1 := congrArg Prod.fst hqp
          have hd : d = p.2 := congrArg Prod.snd hqp
          rw [hq, hd]
          omega }

theorem demandFold {e : Nat} : ∀ (L : List (Nat × Int)) (s : Notes) (added : List Nat)
    (queued : Table Bool) (s' : Notes) (added' : List Nat) (queued' : Table Bool),
    L.foldl (demandStep limit e) (some (s, added, queued)) = some (s', added', queued') →
    DStep limit e L s added queued s' added' queued'
  | [], s, added, queued, s', added', queued', h => by
    have h' : (s, added, queued) = (s', added', queued') := Option.some.inj h
    simp only [Prod.mk.injEq] at h'
    obtain ⟨h1, h2, h3⟩ := h'
    rw [← h1, ← h2, ← h3]
    exact
      { frame := ⟨s.inputs, rfl⟩
        mono := fun _ => Nat.le_refl _
        lim := fun hl => hl
        changed := fun _ hne => absurd rfl hne
        added := fun _ hx => hx
        queuedMono := fun _ hx => hx
        queuedNew := fun _ hx => Or.inl hx
        done := fun _ _ _ hm => by cases hm }
  | p :: L, s, added, queued, s', added', queued', h => by
    rw [List.foldl_cons] at h
    cases hstep : demandStep limit e (some (s, added, queued)) p with
    | none =>
      rw [hstep, demandFold_none] at h
      cases h
    | some r =>
      obtain ⟨s1, added1, queued1⟩ := r
      rw [hstep] at h
      have A := demandStep_spec hstep
      have B := demandFold L s1 added1 queued1 s' added' queued' h
      obtain ⟨t1, ht1⟩ := A.frame
      obtain ⟨t', ht'⟩ := B.frame
      exact
        { frame := ⟨t', by rw [ht', ht1]⟩
          mono := fun x => Nat.le_trans (A.mono x) (B.mono x)
          lim := fun hl => B.lim (A.lim hl)
          changed := fun x hne => by
            by_cases h1 : s'.inputs x = s1.inputs x
            · have h2 : s1.inputs x ≠ s.inputs x := by
                rw [← h1]
                exact hne
              rcases A.changed x h2 with h3 | h3
              · exact Or.inl (B.added x h3)
              · exact Or.inr (B.queuedMono x h3)
            · exact B.changed x h1
          added := fun x hx => B.added x (A.added x hx)
          queuedMono := fun x hx => B.queuedMono x (A.queuedMono x hx)
          queuedNew := fun x hx => by
            rcases B.queuedNew x hx with h1 | h1
            · rcases A.queuedNew x h1 with h2 | h2
              · exact Or.inl h2
              · exact Or.inr (B.added x h2)
            · exact Or.inr h1
          done := fun heq q d hm => by
            have m1 := A.mono e
            have m2 := B.mono e
            have hmid : s'.inputs e = s1.inputs e := by omega
            have hmid' : s1.inputs e = s.inputs e := by omega
            rcases List.mem_cons.mp hm with h1 | h1
            · have a := A.done hmid' q d (by rw [h1]; exact List.mem_singleton.mpr rfl)
              have b := B.mono q
              omega
            · have b := B.done hmid q d h1
              omega }

/-- When the demand checking ends, every entry with a demand has it
met by each of its parents. -/
theorem demands_spec : ∀ (fuel : Nat) (s : Notes) (queue : List Nat) (queued : Table Bool)
    (s' : Notes), demands limit fuel s queue queued = some s' →
    (∀ x, queued x = true → x ∈ queue) →
    (∀ x, s.inputs x ≠ 0 → x ∈ queue
      ∨ ∀ p d, (p, d) ∈ s.parents x → (s.inputs x : Int) - d ≤ (s.inputs p : Int)) →
    (∀ x, s.inputs x ≤ limit) →
    ∃ t, s' = { s with inputs := t } ∧ (∀ x, s.inputs x ≤ t x) ∧ (∀ x, t x ≤ limit)
      ∧ (∀ x, t x ≠ 0 → ∀ p d, (p, d) ∈ s.parents x → (t x : Int) - d ≤ (t p : Int))
  | _, s, [], queued, s', h, _, hQ, hlim => by
    have h1 : s = s' := by simpa [demands] using h
    refine ⟨s.inputs, h1.symm, fun _ => Nat.le_refl _, hlim, fun x hx p d hm => ?_⟩
    rcases hQ x hx with h2 | h2
    · cases h2
    · exact h2 p d hm
  | 0, s, e :: rest, queued, s', h, _, _, _ => by
    simp [demands] at h
  | fuel + 1, s, e :: rest, queued, s', h, hK, hQ, hlim => by
    simp only [demands] at h
    split at h
    · cases h
    · rename_i s1 added1 queued1 hfold
      have D := demandFold _ _ _ _ _ _ _ hfold
      obtain ⟨t1, hs1⟩ := D.frame
      have hK' : ∀ x, queued1 x = true → x ∈ rest ++ added1 := by
        intro x hx
        rcases D.queuedNew x hx with h1 | h1
        · have hxe : x ≠ e := by
            intro he
            rw [he, put_same] at h1
            cases h1
          rw [put_other _ _ hxe] at h1
          rcases List.mem_cons.mp (hK x h1) with h2 | h2
          · exact absurd h2 hxe
          · exact List.mem_append_left _ h2
        · exact List.mem_append_right _ h1
      have hQ' : ∀ x, s1.inputs x ≠ 0 → x ∈ rest ++ added1
          ∨ ∀ p d, (p, d) ∈ s1.parents x → (s1.inputs x : Int) - d ≤ (s1.inputs p : Int) := by
        intro x hx
        by_cases hch : s1.inputs x = s.inputs x
        · have hx0 : s.inputs x ≠ 0 := by
            rw [← hch]
            exact hx
          rcases hQ x hx0 with hq | hq
          · rcases List.mem_cons.mp hq with hxe | hxr
            · right
              intro p d hm
              have hm' : (p, d) ∈ s.parents e := by
                rw [hs1, hxe] at hm
                exact hm
              have hd := D.done (by rw [← hxe]; exact hch) p d hm'
              rw [hxe]
              rw [hxe] at hch
              omega
            · exact Or.inl (List.mem_append_left _ hxr)
          · right
            intro p d hm
            have hm' : (p, d) ∈ s.parents x := by
              rw [hs1] at hm
              exact hm
            have h1 := hq p d hm'
            have h2 := D.mono p
            omega
        · rcases D.changed x hch with ha | hq1
          · exact Or.inl (List.mem_append_right _ ha)
          · exact Or.inl (hK' x hq1)
      obtain ⟨t, hs', hmono, hl, hineq⟩ :=
        demands_spec fuel s1 (rest ++ added1) queued1 s' h hK' hQ' (D.lim hlim)
      refine ⟨t, by rw [hs', hs1], fun x => Nat.le_trans (D.mono x) (hmono x), hl, ?_⟩
      intro x hx p d hm
      exact hineq x hx p d (by rw [hs1]; exact hm)

end Ref
end EIP8337
