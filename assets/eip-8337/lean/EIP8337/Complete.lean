import EIP8337.CompleteRun

/-!
# The reference algorithm is complete

`complete`, at the end: if a code is valid, the reference algorithm
accepts it.  With `sound` (`Sound.lean`): the algorithm accepts a
code if and only if the code is valid.
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

theorem sumTo_const (c : Nat) : ∀ (n : Nat), sumTo n (fun _ => c) = n * c
  | 0 => by simp [sumTo]
  | n + 1 => by
    simp only [sumTo]
    rw [sumTo_const c n, Nat.add_mul, Nat.one_mul]

theorem sumTo_le_mul {f : Nat → Nat} {c : Nat} : ∀ (n : Nat), (∀ i, i < n → f i ≤ c) →
    sumTo n f ≤ n * c
  | 0, _ => by simp [sumTo]
  | n + 1, h => by
    simp only [sumTo]
    have h1 := sumTo_le_mul n (fun i hi => h i (by omega))
    have h2 := h n (by omega)
    rw [Nat.add_mul, Nat.one_mul]
    omega

/-! ## Before the traversal -/

theorem cinv_init : CInv code Notes.init [] [] where
  items := fun it h => by
    have h1 : it = { pc := 0, offset := 0, entry := 0, push := none } :=
      List.mem_singleton.mp h
    rw [h1]
    exact ⟨⟨start, atEntry_start⟩, reachPre_self⟩
  marks := fun pc o e h => absurd h (by simp [Notes.init])
  nets := fun e v h => absurd h (by simp [Notes.init])
  todo := fun e v h => by cases h
  req1 := fun d h => absurd h (by simp [Notes.init])
  req2 := fun d h => absurd h (by simp [Notes.init])
  pend := fun d r oc c h => by
    have h1 : (r, oc, c) ∈ ([] : List (Nat × Int × Nat)) := h
    cases h1
  parents := fun j p d h => by
    have h1 : (p, d) ∈ ([] : List (Nat × Int)) := h
    cases h1
  enterP := fun j p d h => by
    have h1 : (p, d) ∈ ([] : List (Nat × Int)) := h
    cases h1
  jc := fun e c h => by
    have h1 : c ∈ ([] : List Nat) := h
    cases h1
  returning := fun e h => absurd h (by simp [Notes.init])
  dem := fun x h => absurd rfl h

theorem phi_init (n : Nat) : phi n Notes.init = 3 * n + 1 := by
  have h1 : unvisited n Notes.init = n * 3 :=
    (sumTo_congr (g := fun _ => 3) n (fun _ _ => rfl)).trans (sumTo_const 3 n)
  have h2 : pendingCount n Notes.init = n * 0 :=
    (sumTo_congr (g := fun _ => 0) n (fun _ _ => rfl)).trans (sumTo_const 0 n)
  have h3 : Notes.init.work.length = 1 := rfl
  unfold phi
  rw [h1, h2, h3]
  omega

theorem waiting_init (n : Nat) : waiting n Notes.init = 0 := by
  have h : waiting n Notes.init = n * 0 :=
    (sumTo_congr (g := fun _ => 0) n (fun _ _ => rfl)).trans (sumTo_const 0 n)
  rw [h]
  omega

/-! ## The top-level entries -/

/-- Every entry marked top-level has an arrival with no return address. -/
def TopW (code : Code) (top : Table Bool) : Prop :=
  ∀ e, top e = true → ∃ a, AtEntry code e a ∧ a.returnStack = []

/-- The entries below `n` not yet marked. -/
def unmarked (n : Nat) (top : Table Bool) : Nat :=
  sumTo n (fun c => if top c = true then 0 else 1)

theorem topFold_complete (hv : Valid code limit) {s : Notes} (hc : CInv code s [] [])
    {e : Nat} (he : ∃ a, AtEntry code e a ∧ a.returnStack = []) :
    ∀ (L : List Nat), (∀ c, c ∈ L → c ∈ s.jumpChildren e) →
    ∀ (acc : Table Bool × List Nat), TopW code acc.1 → (∀ x, x ∈ acc.2 → acc.1 x = true) →
      (L.foldl topStep acc).2.length + unmarked code.size (L.foldl topStep acc).1
          ≤ acc.2.length + unmarked code.size acc.1
        ∧ TopW code (L.foldl topStep acc).1
        ∧ (∀ x, x ∈ (L.foldl topStep acc).2 → (L.foldl topStep acc).1 x = true)
  | [], _, acc, hT, hA => ⟨Nat.le_refl _, hT, hA⟩
  | c :: L, hL, acc, hT, hA => by
    rw [List.foldl_cons]
    obtain ⟨d, hl⟩ := hc.jc e c (hL c (List.mem_cons.mpr (Or.inl rfl)))
    obtain ⟨a, ha, hrs⟩ := he
    obtain ⟨a', ha', _, hrs', _⟩ := hl a ha
    have hcw : ∃ a, AtEntry code c a ∧ a.returnStack = [] := ⟨a', ha', by rw [hrs', hrs]⟩
    have hcl : c < code.size := ent_lt hv ⟨a', ha'⟩
    have hstep : (topStep acc c).2.length + unmarked code.size (topStep acc c).1
          ≤ acc.2.length + unmarked code.size acc.1
        ∧ TopW code (topStep acc c).1
        ∧ (∀ x, x ∈ (topStep acc c).2 → (topStep acc c).1 x = true) := by
      by_cases hf : acc.1 c = true
      · have e1 : topStep acc c = acc := by
          unfold topStep
          rw [ite_eq_left hf]
        rw [e1]
        exact ⟨Nat.le_refl _, hT, hA⟩
      · have e2 : topStep acc c = (put acc.1 c true, c :: acc.2) := by
          unfold topStep
          rw [ite_eq_right hf]
        rw [e2]
        have hu : sumTo code.size (fun i => if put acc.1 c true i = true then 0 else 1)
              + (if acc.1 c = true then 0 else 1)
            = sumTo code.size (fun i => if acc.1 i = true then 0 else 1)
              + (if put acc.1 c true c = true then 0 else 1) :=
          sumTo_update code.size hcl (fun i hi => by
            show (if put acc.1 c true i = true then 0 else 1) = _
            rw [put_other _ _ hi])
        have h1 : (if acc.1 c = true then 0 else 1) = 1 := ite_eq_right hf
        have h2 : (if put acc.1 c true c = true then 0 else 1) = 0 := by
          rw [put_same]
          rfl
        refine ⟨?_, ?_, ?_⟩
        · show (c :: acc.2).length + unmarked code.size (put acc.1 c true)
            ≤ acc.2.length + unmarked code.size acc.1
          unfold unmarked
          rw [List.length_cons]
          omega
        · intro x hx
          have hx' : put acc.1 c true x = true := hx
          by_cases hxc : x = c
          · rw [hxc]
            exact hcw
          · rw [put_other _ _ hxc] at hx'
            exact hT x hx'
        · intro x hx
          show put acc.1 c true x = true
          by_cases hxc : x = c
          · rw [hxc, put_same]
          · rw [put_other _ _ hxc]
            rcases List.mem_cons.mp hx with h | h
            · exact absurd h hxc
            · exact hA x h
    obtain ⟨m1, t1, a1⟩ := hstep
    obtain ⟨m2, t2, a2⟩ := topFold_complete hv hc ⟨a, ha, hrs⟩ L
      (fun c' h => hL c' (List.mem_cons_of_mem _ h)) (topStep acc c) t1 a1
    exact ⟨Nat.le_trans m2 m1, t2, a2⟩

theorem topLevels_complete (hv : Valid code limit) {s : Notes} (hc : CInv code s [] []) :
    ∀ (fuel : Nat) (todo : List Nat) (top : Table Bool) (r : Option (Table Bool)),
    topLevels s fuel todo top = r →
    todo.length + unmarked code.size top ≤ fuel → TopW code top →
    (∀ x, x ∈ todo → top x = true) → ∃ top', r = some top' ∧ TopW code top'
  | _, [], top, r, h, _, hT, _ => ⟨top, by rw [← h]; simp [topLevels], hT⟩
  | 0, e :: rest, top, r, _, hf, _, _ => by
    rw [List.length_cons] at hf
    omega
  | fuel + 1, e :: rest, top, r, h, hf, hT, hA => by
    simp only [topLevels] at h
    have he := hT e (hA e (List.mem_cons.mpr (Or.inl rfl)))
    obtain ⟨m, t1, a1⟩ := topFold_complete hv hc he (s.jumpChildren e) (fun _ h => h)
      (top, rest) hT (fun x hx => hA x (List.mem_cons_of_mem _ hx))
    have m' : ((s.jumpChildren e).foldl topStep (top, rest)).2.length
        + unmarked code.size ((s.jumpChildren e).foldl topStep (top, rest)).1
        ≤ rest.length + unmarked code.size top := m
    rw [List.length_cons] at hf
    exact topLevels_complete hv hc fuel _ _ r h (by omega) t1 a1

/-! ## The demands -/

/-- How far the demands are below the limit, in all. -/
def slack (n limit : Nat) (t : Table Nat) : Nat := sumTo n (fun x => limit - t x)

theorem demandStep_complete (hv : Valid code limit) {e : Nat} {s : Notes} {added : List Nat}
    {queued : Table Bool} {p : Nat × Int} {r : Option (Notes × List Nat × Table Bool)}
    (h : demandStep limit e (some (s, added, queued)) p = r)
    (hpw : ParW code p.1 e p.2) (hpe : Ent code p.1)
    (hW : ∀ x, s.inputs x ≠ 0 → DemW code x (s.inputs x)) (he0 : s.inputs e ≠ 0)
    (hlim : ∀ x, s.inputs x ≤ limit) (hA : ∀ x, x ∈ added → s.inputs x ≠ 0) :
    ∃ s1 added1 queued1, r = some (s1, added1, queued1)
      ∧ (∀ x, s1.inputs x ≠ 0 → DemW code x (s1.inputs x))
      ∧ (∀ x, s.inputs x ≤ s1.inputs x) ∧ (∀ x, s1.inputs x ≤ limit)
      ∧ added1.length + slack code.size limit s1.inputs
          ≤ added.length + slack code.size limit s.inputs
      ∧ (∀ x, x ∈ added1 → s1.inputs x ≠ 0) ∧ s1.parents = s.parents := by
  simp only [demandStep] at h
  split at h
  · rename_i hgt
    generalize hvv : (((s.inputs e : Nat) : Int) - p.2).toNat = v at h
    have hnn : ((v : Nat) : Int) = ((s.inputs e : Nat) : Int) - p.2 := by
      rw [← hvv]
      exact Int.toNat_of_nonneg (by omega)
    have hd : DemW code p.1 v := demW_par hpw (hW e he0) hnn.symm
    have hle : v ≤ limit := demW_le hv hpe hd
    have hpl : p.1 < code.size := ent_lt hv hpe
    have hmono : ∀ x, s.inputs x ≤ put s.inputs p.1 v x := by
      intro x
      by_cases hx : x = p.1
      · rw [hx, put_same]
        omega
      · rw [put_other _ _ hx]
        exact Nat.le_refl _
    have hlim' : ∀ x, put s.inputs p.1 v x ≤ limit := by
      intro x
      by_cases hx : x = p.1
      · rw [hx, put_same]
        exact hle
      · rw [put_other _ _ hx]
        exact hlim x
    have hW' : ∀ x, put s.inputs p.1 v x ≠ 0 → DemW code x (put s.inputs p.1 v x) := by
      intro x hx
      by_cases hxp : x = p.1
      · rw [hxp, put_same]
        exact hd
      · rw [put_other _ _ hxp] at hx ⊢
        exact hW x hx
    have hsl : slack code.size limit (put s.inputs p.1 v) + 1
        ≤ slack code.size limit s.inputs := by
      have hu : sumTo code.size (fun x => limit - put s.inputs p.1 v x)
            + (limit - s.inputs p.1)
          = sumTo code.size (fun x => limit - s.inputs x)
            + (limit - put s.inputs p.1 v p.1) :=
        sumTo_update (f := fun x => limit - s.inputs x)
          (g := fun x => limit - put s.inputs p.1 v x) code.size hpl (fun i hi => by
            show limit - put s.inputs p.1 v i = limit - s.inputs i
            rw [put_other _ _ hi])
      rw [put_same] at hu
      unfold slack
      have hl1 := hlim p.1
      omega
    have hpos : put s.inputs p.1 v p.1 ≠ 0 := by
      rw [put_same]
      omega
    split at h
    · rename_i hover
      omega
    · split at h
      · rw [← h]
        refine ⟨_, _, _, rfl, hW', hmono, hlim', ?_, ?_, rfl⟩
        · show added.length + slack code.size limit (put s.inputs p.1 v)
            ≤ added.length + slack code.size limit s.inputs
          omega
        intro x hx
        have h1 := hmono x
        have h2 := hA x hx
        show put s.inputs p.1 v x ≠ 0
        omega
      · rw [← h]
        refine ⟨_, _, _, rfl, hW', hmono, hlim', ?_, ?_, rfl⟩
        · show (added ++ [p.1]).length + slack code.size limit (put s.inputs p.1 v)
            ≤ added.length + slack code.size limit s.inputs
          rw [List.length_append, List.length_singleton]
          omega
        · intro x hx
          show put s.inputs p.1 v x ≠ 0
          rcases List.mem_append.mp hx with h1 | h1
          · have h2 := hmono x
            have h3 := hA x h1
            omega
          · rw [List.mem_singleton.mp h1]
            exact hpos
  · rw [← h]
    exact ⟨s, added, queued, rfl, hW, fun _ => Nat.le_refl _, hlim, Nat.le_refl _, hA, rfl⟩

theorem demandFold_complete (hv : Valid code limit) {e : Nat} :
    ∀ (L : List (Nat × Int)), (∀ p, p ∈ L → ParW code p.1 e p.2 ∧ Ent code p.1) →
    ∀ (s : Notes) (added : List Nat) (queued : Table Bool)
      (r : Option (Notes × List Nat × Table Bool)),
    L.foldl (demandStep limit e) (some (s, added, queued)) = r →
    (∀ x, s.inputs x ≠ 0 → DemW code x (s.inputs x)) → s.inputs e ≠ 0 →
    (∀ x, s.inputs x ≤ limit) → (∀ x, x ∈ added → s.inputs x ≠ 0) →
    ∃ s1 added1 queued1, r = some (s1, added1, queued1)
      ∧ (∀ x, s1.inputs x ≠ 0 → DemW code x (s1.inputs x))
      ∧ (∀ x, s.inputs x ≤ s1.inputs x) ∧ (∀ x, s1.inputs x ≤ limit)
      ∧ added1.length + slack code.size limit s1.inputs
          ≤ added.length + slack code.size limit s.inputs
      ∧ (∀ x, x ∈ added1 → s1.inputs x ≠ 0) ∧ s1.parents = s.parents
  | [], _, s, added, queued, r, h, hW, _, hlim, hA =>
    ⟨s, added, queued, h.symm, hW, fun _ => Nat.le_refl _, hlim, Nat.le_refl _, hA, rfl⟩
  | p :: L, hL, s, added, queued, r, h, hW, he0, hlim, hA => by
    rw [List.foldl_cons] at h
    obtain ⟨hpw, hpe⟩ := hL p (List.mem_cons.mpr (Or.inl rfl))
    obtain ⟨s1, a1, q1, hs, hW1, hm1, hl1, hme1, hA1, hp1⟩ :=
      demandStep_complete hv rfl hpw hpe hW he0 hlim hA
    rw [hs] at h
    have he1 : s1.inputs e ≠ 0 := by
      have := hm1 e
      omega
    obtain ⟨s2, a2, q2, hs2, hW2, hm2, hl2, hme2, hA2, hp2⟩ :=
      demandFold_complete hv L (fun p' hp' => hL p' (List.mem_cons_of_mem _ hp')) s1 a1 q1 r h
        hW1 he1 hl1 hA1
    exact ⟨s2, a2, q2, hs2, hW2, fun x => Nat.le_trans (hm1 x) (hm2 x), hl2,
      Nat.le_trans hme2 hme1, hA2, by rw [hp2, hp1]⟩

theorem demands_complete (hv : Valid code limit) :
    ∀ (fuel : Nat) (s : Notes) (queue : List Nat) (queued : Table Bool) (r : Option Notes),
    demands limit fuel s queue queued = r →
    (∀ j p d, (p, d) ∈ s.parents j → ParW code p j d ∧ Ent code p) →
    (∀ x, s.inputs x ≠ 0 → DemW code x (s.inputs x)) →
    (∀ x, x ∈ queue → s.inputs x ≠ 0) → (∀ x, s.inputs x ≤ limit) →
    queue.length + slack code.size limit s.inputs ≤ fuel →
    ∃ s', r = some s' ∧ (∀ x, s'.inputs x ≠ 0 → DemW code x (s'.inputs x))
  | _, s, [], queued, r, h, _, hW, _, _, _ => ⟨s, by rw [← h]; simp [demands], hW⟩
  | 0, s, e :: rest, queued, r, _, _, _, _, _, hf => by
    rw [List.length_cons] at hf
    omega
  | fuel + 1, s, e :: rest, queued, r, h, hP, hW, hZ, hlim, hf => by
    simp only [demands] at h
    obtain ⟨s1, a1, q1, hfold, hW1, hmono, hlim1, hmeas, hA1, hpar⟩ :=
      demandFold_complete hv (s.parents e) (fun p hp => hP e p.1 p.2 hp) s []
        (put queued e false) _ rfl hW (hZ e (List.mem_cons.mpr (Or.inl rfl))) hlim
        (fun x hx => by cases hx)
    simp only [hfold] at h
    have hmeas' : a1.length + slack code.size limit s1.inputs
        ≤ slack code.size limit s.inputs := by
      have h0 : ([] : List Nat).length = 0 := rfl
      omega
    rw [List.length_cons] at hf
    refine demands_complete hv fuel s1 (rest ++ a1) q1 r h
      (fun j p d hx => hP j p d (by rw [← hpar]; exact hx)) hW1 ?_ hlim1
      (by rw [List.length_append]; omega)
    intro x hx
    rcases List.mem_append.mp hx with h1 | h1
    · have h2 := hmono x
      have h3 := hZ x (List.mem_cons_of_mem _ h1)
      omega
    · exact hA1 x h1

/-- The budget of the demand checking is enough to begin with. -/
theorem demands_budget (n limit : Nat) (t : Table Nat) (p : Nat → Bool) :
    ((List.range n).filter p).length + slack n limit t ≤ (n + 2) * (limit + 2) := by
  have hq := List.length_filter_le p (List.range n)
  rw [List.length_range] at hq
  have hsl : slack n limit t ≤ n * limit := sumTo_le_mul n (fun i _ => Nat.sub_le _ _)
  rw [Nat.add_mul, Nat.mul_add, Nat.mul_add]
  omega

/-! ## The whole -/

/-- In valid code the reference algorithm reaches a result. -/
theorem search_complete (hv : Valid code limit) : ∃ s, search code limit = some s := by
  cases hs : search code limit with
  | some s => exact ⟨s, rfl⟩
  | none =>
    exfalso
    have hbud : budget code = 8 * (code.size + 2) := rfl
    obtain ⟨s1', hrun, hc1⟩ := run_complete hv (budget code) Notes.init
      (inv_init hv.nonempty) cinv_init (fun _ _ => rfl)
      (by rw [phi_init]; omega) (by rw [phi_init, waiting_init]; omega)
    obtain ⟨hinv1, hw1⟩ := run_inv (budget code) Notes.init s1' (inv_init hv.nonempty) hrun
    simp only [search] at hs
    split at hs
    · rename_i h0
      exact hv.nonempty h0
    · split at hs
      · rename_i heq
        rw [hrun] at heq
        cases heq
      · rename_i s1 heq
        rw [hrun] at heq
        cases heq
        split at hs
        · rename_i htop
          obtain ⟨top', h1, _⟩ := topLevels_complete hv hc1 _ _ _ _ htop
            (by
              have hu : unmarked code.size (put (fun _ => false) 0 true) ≤ code.size * 1 :=
                sumTo_le_mul code.size (fun i _ => by split <;> omega)
              have h1 : ([0] : List Nat).length = 1 := rfl
              omega)
            (by
              intro e he
              by_cases h : e = 0
              · rw [h]
                exact ⟨start, atEntry_start, rfl⟩
              · rw [put_other _ _ h] at he
                exact absurd he (by simp))
            (by
              intro x hx
              rw [List.mem_singleton.mp hx]
              exact put_same _ _ _)
          cases h1
        · rename_i top htop
          obtain ⟨top', h1, htw⟩ := topLevels_complete hv hc1 _ _ _ _ htop
            (by
              have hu : unmarked code.size (put (fun _ => false) 0 true) ≤ code.size * 1 :=
                sumTo_le_mul code.size (fun i _ => by split <;> omega)
              have h1 : ([0] : List Nat).length = 1 := rfl
              omega)
            (by
              intro e he
              by_cases h : e = 0
              · rw [h]
                exact ⟨start, atEntry_start, rfl⟩
              · rw [put_other _ _ h] at he
                exact absurd he (by simp))
            (by
              intro x hx
              rw [List.mem_singleton.mp hx]
              exact put_same _ _ _)
          cases h1
          split at hs
          · rename_i hany
            rw [List.any_eq_true] at hany
            obtain ⟨e, _, he⟩ := hany
            rw [Bool.and_eq_true] at he
            obtain ⟨a, ha, hrs⟩ := htw e he.1
            obtain ⟨o, hret⟩ := hc1.returning e he.2
            exact retW_top hv ha hrs hret
          · split at hs
            · rename_i hdem
              obtain ⟨s3, h3, _⟩ := demands_complete hv _ _ _ _ _ hdem
                hc1.parents hc1.dem
                (fun x hx => by
                  have h1 := (List.mem_filter.mp hx).2
                  simpa using h1)
                hinv1.lim
                (demands_budget _ _ _ _)
              cases h3
            · rename_i s3 hdem
              obtain ⟨s3', h3, hW3⟩ := demands_complete hv _ _ _ _ _ hdem
                hc1.parents hc1.dem
                (fun x hx => by
                  have h1 := (List.mem_filter.mp hx).2
                  simpa using h1)
                hinv1.lim
                (demands_budget _ _ _ _)
              cases h3
              split at hs
              · cases hs
              · rename_i hne
                apply hne
                apply Classical.byContradiction
                intro hn0
                exact hn0 (demW_start hv (hW3 0 hn0))

/-- **The reference algorithm is complete.**  If a code is valid, it
accepts the code. -/
theorem complete (code : Code) (limit : Nat) (hv : Valid code limit) :
    validate code limit = true := by
  obtain ⟨s, hs⟩ := search_complete hv
  unfold validate
  rw [hs]
  rfl

/-- The reference algorithm accepts a code if and only if the code is
valid. -/
theorem validate_iff (code : Code) (limit : Nat) :
    validate code limit = true ↔ Valid code limit :=
  ⟨sound code limit, complete code limit⟩

#print axioms complete
#print axioms validate_iff

end Ref
end EIP8337
