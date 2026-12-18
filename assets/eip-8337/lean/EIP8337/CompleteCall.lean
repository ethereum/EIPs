import EIP8337.CompleteEnter

/-!
# Completeness: a first visit, and a call
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- The witnesses after a first visit, from what the visit added. -/
theorem cvisit_core {s s' : Notes} {T' : Todo} {it : Item} {o : Int} {e : Nat}
    (hc : CInv code s [] [it])
    (hent : Ent code e) (hreach : Reach code e it.pc o)
    (hv' : s'.visited = put s.visited it.pc (some (o, e)))
    (hnet : s'.net = s.net) (hep : s'.enterParents = s.enterParents)
    (hjc : s'.jumpChildren = s.jumpChildren)
    (hitems : ∀ x, x ∈ s'.work → x ∈ s.work ∨ CItem code x)
    (hr1 : ∀ d, s'.required d = 1 → opAt code d = JUMPDEST ∨ opAt code d = CALLDEST)
    (hr2 : ∀ d, s'.required d = 2 → opAt code d = CALLDEST)
    (hpend : ∀ d r oc c, (r, oc, c) ∈ s'.pending d → (r, oc, c) ∈ s.pending d
      ∨ ∃ pc o, r = pc + 1 ∧ oc = offAfter code pc o ∧ opAt code pc = CALLSUB
          ∧ destination code pc = some d ∧ Ent code c ∧ Reach code c pc o)
    (hpar : ∀ j p d, (p, d) ∈ s'.parents j → (p, d) ∈ s.parents j
      ∨ (ParW code p j d ∧ Ent code p))
    (hret : ∀ e', s'.returning e' = true → s.returning e' = true ∨ ∃ o, RetW code e' o)
    (hdem : ∀ x, s'.inputs x ≠ 0 → s'.inputs x = s.inputs x ∨ DemW code x (s'.inputs x))
    (htodo : ∀ e' v, (e', v) ∈ T' → Ent code e' ∧ RetW code e' v) :
    CInv code s' T' [] where
  items := fun x hx => by
    rcases hitems x hx with h | h
    · exact hc.items x (List.mem_append_right _ h)
    · exact h
  marks := fun pc o' e' h => by
    rw [hv'] at h
    by_cases hp : pc = it.pc
    · rw [hp, put_same] at h
      have h2 : (o, e) = (o', e') := Option.some.inj h
      have ho : o = o' := congrArg Prod.fst h2
      have he : e = e' := congrArg Prod.snd h2
      rw [hp, ← ho, ← he]
      exact ⟨hent, hreach⟩
    · rw [put_other _ _ hp] at h
      exact hc.marks pc o' e' h
  nets := fun e' v h => hc.nets e' v (by rw [← hnet]; exact h)
  todo := htodo
  req1 := hr1
  req2 := hr2
  pend := fun d r oc c h => by
    rcases hpend d r oc c h with h1 | h1
    · exact hc.pend d r oc c h1
    · exact h1
  parents := fun j p d h => by
    rcases hpar j p d h with h1 | h1
    · exact hc.parents j p d h1
    · exact h1
  enterP := fun j p d h => hc.enterP j p d (by rw [← hep]; exact h)
  jc := fun e' c h => hc.jc e' c (by rw [← hjc]; exact h)
  returning := fun e' h => by
    rcases hret e' h with h1 | h1
    · exact hc.returning e' h1
    · exact h1
  dem := fun x hx => by
    rcases hdem x hx with h1 | h1
    · rw [h1]
      exact hc.dem x (by rw [← h1]; exact hx)
    · exact h1

theorem phi_of {n : Nat} {s s' : Notes} {k j : Nat}
    (hw : s'.work.length = s.work.length + k) (hvis : s'.visited = s.visited)
    (hpend : pendingCount n s' = pendingCount n s + j) : phi n s' = phi n s + k + j := by
  unfold phi unvisited
  rw [hw, hvis, hpend]
  omega

/-- Marking an instruction takes three from what is left to do. -/
theorem base_phi {n : Nat} {s : Notes} {it : Item} {o : Int} {e : Nat} {t : Table Nat}
    (hpc : it.pc < n) (hvis : s.visited it.pc = none) :
    phi n (base s it o e t) + 3 = phi n s := by
  have h := sumTo_mark n s.visited (o, e) hpc hvis
  have hu : unvisited n (base s it o e t) + 3 = unvisited n s := h
  have hp : pendingCount n (base s it o e t) = pendingCount n s := rfl
  have hw : (base s it o e t).work.length = s.work.length := rfl
  unfold phi
  rw [hw, hp]
  omega

theorem raise_none {s : Notes} {entry : Nat} {need : Int}
    (h : raise limit s entry need = none) :
    need > ((s.inputs entry : Nat) : Int) ∧ need > (limit : Int) := by
  unfold raise at h
  split at h
  · rename_i hgt
    split at h
    · rename_i hl
      exact ⟨hgt, hl⟩
    · cases h
  · cases h

/-- What a raised demand is. -/
theorem raise_val {s s' : Notes} {entry : Nat} {need : Int}
    (h : raise limit s entry need = some s') :
    ∀ x, s'.inputs x = s.inputs x ∨ (x = entry ∧ ((s'.inputs x : Nat) : Int) = need) := by
  unfold raise at h
  split at h
  · rename_i hgt
    split at h
    · cases h
    · have hs := Option.some.inj h
      rw [← hs]
      intro x
      by_cases hx : x = entry
      · right
        refine ⟨hx, ?_⟩
        show ((put s.inputs entry need.toNat x : Nat) : Int) = need
        rw [hx, put_same]
        exact Int.toNat_of_nonneg (by omega)
      · left
        exact put_other _ _ hx
  · have hs := Option.some.inj h
    rw [← hs]
    exact fun _ => Or.inl rfl

/-- What is known, in valid code, when a first visit reaches the
instruction's own kind. -/
structure CCtx (code : Code) (limit : Nat) (s : Notes) (it : Item) (o : Int) (e : Nat)
    (t : Table Nat) : Prop where
  hv : Valid code limit
  c : CInv code s [] [it]
  vis : s.visited it.pc = none
  lt : it.pc < code.size
  ent : Ent code e
  reach : Reach code e it.pc o
  re : Reachable code it.pc
  push : it.push = destination code it.pc
    ∨ opAt code it.pc = JUMPDEST ∨ opAt code it.pc = CALLDEST
  dem : ∀ x, t x ≠ 0 → t x = s.inputs x ∨ DemW code x (t x)
  pendLt : ∀ d, code.size ≤ d → s.pending d = []
  wb : 1 + code.size + waiting code.size s ≤ budget code

/-- A `CALLSUB` is never rejected in valid code. -/
theorem visitCall_complete {s : Notes} {it : Item} {o : Int} {e : Nat} {t : Table Nat}
    (c : CCtx code limit s it o e t) (hop : opAt code it.pc = CALLSUB) {r : Option Notes}
    (h : visitCall code (base s it o e t) (it.pc + (infoAt code it.pc).size)
      (offAfter code it.pc o) e it.push = r) :
    ∃ s', r = some s' ∧ CInv code s' [] []
      ∧ phi code.size s' ≤ phi code.size (base s it o e t) + 2
      ∧ waiting code.size s' = waiting code.size s
      ∧ (∀ d, code.size ≤ d → s'.pending d = []) := by
  obtain ⟨dest, hd, hdl, _, hdc⟩ := c.hv.c3 it.pc c.re hop
  have hpush : it.push = some dest := by
    rcases c.push with h1 | h1 | h1
    · rw [h1, hd]
    · rw [hop] at h1
      exact absurd h1 (by decide)
    · rw [hop] at h1
      exact absurd h1 (by decide)
  have hinfo : infoAt code it.pc = ⟨1, 1, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_callsub
  have hpar : ParW code e dest (offAfter code it.pc o) := reach_call c.hv c.reach hop hd
  have hr1 : ∀ d, put s.required dest 2 d = 1 →
      opAt code d = JUMPDEST ∨ opAt code d = CALLDEST := by
    intro d h1
    by_cases hdd : d = dest
    · rw [hdd, put_same] at h1
      exact absurd h1 (by decide)
    · rw [put_other _ _ hdd] at h1
      exact c.c.req1 d h1
  have hr2 : ∀ d, put s.required dest 2 d = 2 → opAt code d = CALLDEST := by
    intro d h2
    by_cases hdd : d = dest
    · rw [hdd]
      exact hdc
    · rw [put_other _ _ hdd] at h2
      exact c.c.req2 d h2
  have hpar' : ∀ j p d, (p, d) ∈ put s.parents dest
        (s.parents dest ++ [(e, offAfter code it.pc o)]) j →
      (p, d) ∈ s.parents j ∨ (ParW code p j d ∧ Ent code p) := by
    intro j p d hx
    rcases mem_put_append_cases hx with h1 | ⟨hj, h1⟩
    · exact Or.inl h1
    · have hp' : p = e := congrArg Prod.fst h1
      have hd' : d = offAfter code it.pc o := congrArg Prod.snd h1
      rw [hj, hp', hd']
      exact Or.inr ⟨hpar, c.ent⟩
  rw [hinfo, hpush] at h
  simp only [visitCall] at h
  split at h
  · omega
  · split at h
    · rename_i hchk
      exact absurd hdc hchk.2
    · split at h
      · rename_i v hnv
        have hnv' : s.net dest = some v := hnv
        rw [← h]
        refine ⟨_, rfl, ?_, ?_, rfl, c.pendLt⟩
        · refine cvisit_core c.c c.ent c.reach rfl rfl rfl rfl ?_ hr1 hr2
            (fun _ _ _ _ hx => Or.inl hx) hpar' (fun _ hx => Or.inl hx) c.dem
            (fun _ _ hx => by cases hx)
          intro x hx
          rcases List.mem_cons.mp hx with h1 | h1
          · rw [h1]
            exact Or.inr ⟨c.ent, reach_return c.hv c.reach hop hd (c.c.nets dest v hnv').2⟩
          · rcases List.mem_cons.mp h1 with h2 | h2
            · rw [h2]
              exact Or.inr ⟨ent_of_parW hpar c.ent, reachPre_self⟩
            · exact Or.inl h2
        · exact Nat.le_of_eq (phi_of (k := 2) (j := 0) rfl rfl rfl)
      · rename_i hnv
        rw [← h]
        refine ⟨_, rfl, ?_, ?_, rfl, ?_⟩
        · refine cvisit_core c.c c.ent c.reach rfl rfl rfl rfl ?_ hr1 hr2 ?_ hpar'
            (fun _ hx => Or.inl hx) c.dem (fun _ _ hx => by cases hx)
          · intro x hx
            rcases List.mem_cons.mp hx with h1 | h1
            · rw [h1]
              exact Or.inr ⟨ent_of_parW hpar c.ent, reachPre_self⟩
            · exact Or.inl h1
          · intro d r' oc c' hx
            rcases mem_put_append_cases hx with h1 | ⟨hj, h1⟩
            · exact Or.inl h1
            · have hr' : r' = it.pc + 1 := congrArg Prod.fst h1
              have hoc : oc = offAfter code it.pc o := congrArg (fun x => x.2.1) h1
              have hc' : c' = e := congrArg (fun x => x.2.2) h1
              rw [hj, hr', hoc, hc']
              exact Or.inr ⟨it.pc, o, rfl, rfl, hop, hd, c.ent, c.reach⟩
        · refine Nat.le_of_eq ?_
          refine phi_of (k := 1) (j := 1) rfl rfl ?_
          exact sumTo_put_append code.size (base s it o e t).pending (k := dest)
            (it.pc + 1, offAfter code it.pc o, e) hdl
        · intro d hd'
          show put s.pending dest (s.pending dest ++ [(it.pc + 1, offAfter code it.pc o, e)]) d = []
          rw [put_other _ _ (by omega)]
          exact c.pendLt d hd'

end Ref
end EIP8337
