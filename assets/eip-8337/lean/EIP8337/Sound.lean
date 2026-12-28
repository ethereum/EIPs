import EIP8337.SoundEnd

/-!
# The reference algorithm is sound

`sound`, at the end: if the reference algorithm accepts a code, the
code is valid.  Nothing is added to the algorithm, and nothing is
assumed of it.

The notes the algorithm ends with are a good record of the code
(`search_good`), and a code with a good record is valid (`good_valid`,
in `RecordValid.lean`).
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- The notes the algorithm ends with, as a record. -/
def recordOf (s : Notes) : Record :=
  { mark := s.visited, net := s.net, demand := s.inputs, top := s.topLevel }

theorem foldl_put_true : ∀ (l : List Nat) (q : Table Bool) (x : Nat),
    (l.foldl (fun q e => put q e true) q) x = true → q x = true ∨ x ∈ l
  | [], _, _, h => Or.inl h
  | e :: l, q, x, h => by
    rw [List.foldl_cons] at h
    rcases foldl_put_true l _ x h with h1 | h1
    · by_cases hxe : x = e
      · exact Or.inr (by rw [hxe]; exact List.mem_cons.mpr (Or.inl rfl))
      · rw [put_other _ _ hxe] at h1
        exact Or.inl h1
    · exact Or.inr (List.mem_cons_of_mem _ h1)

/-- The notes at the end make a good record. -/
theorem good_of_final {s1 : Notes} {top : Table Bool} {t : Table Nat}
    (hne : code.size ≠ 0) (hinv : Inv code limit s1 [] []) (hw : s1.work = [])
    (htop0 : top 0 = true)
    (hclosed : ∀ e c, top e = true → c ∈ s1.jumpChildren e → top c = true)
    (hret : ∀ e, e < code.size → ¬ (top e = true ∧ s1.returning e = true))
    (hmono : ∀ x, s1.inputs x ≤ t x) (hlim : ∀ x, t x ≤ limit)
    (hineq : ∀ x, t x ≠ 0 → ∀ p d, (p, d) ∈ s1.parents x → (t x : Int) - d ≤ (t p : Int))
    (ht0 : t 0 = 0) :
    Good code limit { mark := s1.visited, net := s1.net, demand := t, top := top } := by
  have noOwed : ∀ j o e, ¬ Owed s1 [] j o e := by
    intro j o e h
    obtain ⟨it, hm, _⟩ := h
    have hm' : it ∈ s1.work := hm
    rw [hw] at hm'
    cases hm'
  have est : ∀ {j : Nat} {o : Int} {e : Nat}, FlowOK code s1 [] [] j o e →
      Est code s1 [] j o e := fun h => h.resolve_right (noOwed _ _ _)
  have flows : ∀ (j : Nat) (o : Int) (e : Nat), Est code s1 [] j o e →
      Flows code { mark := s1.visited, net := s1.net, demand := t, top := top } j o e := by
    intro j o e hest hj
    rcases hest with h | ⟨hc, hv⟩ | ⟨hc, hv, hl⟩
    · omega
    · rw [ite_eq_right hc]
      exact hv
    · rw [ite_eq_left hc]
      refine ⟨hv, ?_⟩
      unfold Link
      rcases hl with ⟨hej, ho⟩ | ⟨hp, hjc, hn⟩
      · rw [hej, ho]
        refine ⟨?_, fun _ => by omega, fun h => h⟩
        show whenSome (s1.net j) (fun v => s1.net j = some (0 + v))
        cases hnj : s1.net j with
        | none => trivial
        | some v =>
          show some v = some (0 + v)
          rw [Int.zero_add]
      · refine ⟨?_, fun h0 => hineq j h0 e o hp, fun hteq => hclosed e j hteq hjc⟩
        unfold NetLink at hn
        show whenSome (s1.net j) (fun v => s1.net e = some (o + v))
        cases hnj : s1.net j with
        | none => trivial
        | some v =>
          simp only [hnj] at hn
          rcases hn with h | h
          · exact h
          · cases h
  unfold Good
  refine ⟨hne, est_self (est hinv.start) (by omega), htop0, ht0, fun e _ => hlim e, ?_⟩
  intro pc _
  unfold GoodAt
  show whenSome (s1.visited pc) _
  cases hm : s1.visited pc with
  | none => trivial
  | some m =>
    obtain ⟨o, e⟩ := m
    have M := hinv.marks pc o e hm
    show GoodMark code { mark := s1.visited, net := s1.net, demand := t, top := top } pc o e
    unfold GoodMark
    refine ⟨M.valid, M.ent, ?_, ?_, ?_, ?_, ?_⟩
    · have h1 := M.pops
      have h2 := hmono e
      show ((infoAt code pc).pops : Int) - o ≤ (t e : Int)
      omega
    · intro ht
      exact flows _ _ _ (est (M.fall ht))
    · intro hj
      obtain ⟨d, hd, hlt, hr, hf⟩ := M.jump hj
      rw [hd]
      have he := est hf
      have hvd : ∃ m, s1.visited d = some m := by
        rcases he with h | ⟨_, hv⟩ | ⟨_, hv, _⟩
        · omega
        · exact ⟨_, hv⟩
        · exact ⟨_, hv⟩
      obtain ⟨md, hmd⟩ := hvd
      have Md := hinv.marks d md.1 md.2 hmd
      refine ⟨hlt, Md.instr, ?_, flows _ _ _ he⟩
      rcases hr with h1 | h2
      · exact Md.req1 h1
      · exact Or.inr (Md.req2 h2)
    · intro hc
      obtain ⟨d, hd, hlt, hr, hp, hv, hcr⟩ := M.call hc
      rw [hd]
      have hvd : s1.visited d = some (0, d) := hv.resolve_right (noOwed _ _ _)
      have Md := hinv.marks d 0 d hvd
      refine ⟨hlt, Md.instr, Md.req2 hr, hvd, ?_, ?_⟩
      · show (t d : Int) - offAfter code pc o ≤ (t e : Int)
        by_cases h0 : t d = 0
        · have hinfo : infoAt code pc = ⟨1, 1, 0, true⟩ := by
            unfold infoAt
            rw [hc]
            exact info_callsub
          have hoa : offAfter code pc o = o - 1 := by
            unfold offAfter
            rw [hinfo]
            simp
          have hp1 : ((infoAt code pc).pops : Int) = 1 := by
            rw [hinfo]
            rfl
          have h1 := M.pops
          have h2 := hmono e
          rw [hoa]
          rw [hp1] at h1
          omega
        · exact hineq d h0 e _ hp
      · unfold CallRet at hcr
        show whenSome (s1.net d) _
        cases hnd : s1.net d with
        | none => trivial
        | some v =>
          simp only [hnd] at hcr
          exact flows _ _ _ (est hcr)
    · intro hr
      obtain ⟨h1, h2⟩ := M.ret hr
      refine ⟨h2.resolve_right (fun h => by cases h), ?_⟩
      show top e = false
      cases hteq : top e with
      | false => rfl
      | true => exact absurd ⟨hteq, h1⟩ (hret e M.ent)

/-- The notes the reference algorithm ends with are a good record. -/
theorem search_good {s : Notes} (h : search code limit = some s) :
    Good code limit (recordOf s) := by
  simp only [search] at h
  split at h
  · cases h
  · rename_i hne
    split at h
    · cases h
    · rename_i s1 hrun
      split at h
      · cases h
      · rename_i top htop
        split at h
        · cases h
        · rename_i hany
          split at h
          · cases h
          · rename_i s3 hdem
            split at h
            · rename_i h0
              cases h
              obtain ⟨hinv, hw⟩ := run_inv _ _ _ (inv_init hne) hrun
              obtain ⟨htm, hclosed⟩ := topLevels_closed s1 _ _ _ top (by
                intro e he
                left
                by_cases h : e = 0
                · rw [h]
                  exact List.mem_singleton.mpr rfl
                · rw [put_other _ _ h] at he
                  exact absurd he (by simp)) htop
              obtain ⟨t, hs3, hmono, hlim, hineq⟩ := demands_spec _ _ _ _ _ hdem
                (fun x hx => (foldl_put_true _ _ x hx).resolve_left (by simp))
                (fun x hx => Or.inl (List.mem_filter.mpr
                  ⟨List.mem_range.mpr (hinv.inputsLt x hx), by simpa using hx⟩))
                hinv.lim
              subst hs3
              show Good code limit { mark := s1.visited, net := s1.net, demand := t, top := top }
              exact good_of_final (s1 := s1) hne hinv hw (htm 0 (put_same _ _ _)) hclosed
                (fun e he hh => hany (by
                  rw [List.any_eq_true]
                  exact ⟨e, List.mem_range.mpr he, by
                    rw [Bool.and_eq_true]
                    exact hh⟩))
                hmono hlim hineq h0
            · cases h

/-- **The reference algorithm is sound.**  If it accepts a code, the
code is valid. -/
theorem sound (code : Code) (limit : Nat) (h : validate code limit = true) :
    Valid code limit := by
  unfold validate at h
  cases hs : search code limit with
  | none =>
    rw [hs] at h
    cases h
  | some s => exact good_valid (search_good hs)

#print axioms sound

end Ref
end EIP8337
