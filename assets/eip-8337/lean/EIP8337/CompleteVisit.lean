import EIP8337.CompleteCall

/-!
# Completeness: the other kinds of instruction, one step, and the traversal
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- A `JUMP` or `JUMPI` is never rejected in valid code. -/
theorem visitJump_complete {s : Notes} {it : Item} {o : Int} {e : Nat} {t : Table Nat}
    (c : CCtx code limit s it o e t) (hop : opAt code it.pc = JUMP ∨ opAt code it.pc = JUMPI)
    {r : Option Notes}
    (h : visitJump code (base s it o e t) (opAt code it.pc)
      (it.pc + (infoAt code it.pc).size) (offAfter code it.pc o) e it.push = r) :
    ∃ s', r = some s' ∧ CInv code s' [] []
      ∧ phi code.size s' ≤ phi code.size (base s it o e t) + 2
      ∧ waiting code.size s' = waiting code.size s
      ∧ (∀ d, code.size ≤ d → s'.pending d = []) := by
  obtain ⟨dest, hd, hdl, _, hlab⟩ := c.hv.c2 it.pc c.re hop
  have hpush : it.push = some dest := by
    rcases c.push with h1 | h1 | h1
    · rw [h1, hd]
    · rcases hop with a | a <;> (rw [a] at h1; exact absurd h1 (by decide))
    · rcases hop with a | a <;> (rw [a] at h1; exact absurd h1 (by decide))
  have hr1 : ∀ d, (if s.required dest = 0 then put s.required dest 1 else s.required) d = 1 →
      opAt code d = JUMPDEST ∨ opAt code d = CALLDEST := by
    intro d h1
    by_cases h0 : s.required dest = 0
    · rw [ite_eq_left h0] at h1
      by_cases hdd : d = dest
      · rw [hdd]
        exact hlab
      · rw [put_other _ _ hdd] at h1
        exact c.c.req1 d h1
    · rw [ite_eq_right h0] at h1
      exact c.c.req1 d h1
  have hr2 : ∀ d, (if s.required dest = 0 then put s.required dest 1 else s.required) d = 2 →
      opAt code d = CALLDEST := by
    intro d h2
    by_cases h0 : s.required dest = 0
    · rw [ite_eq_left h0] at h2
      by_cases hdd : d = dest
      · rw [hdd, put_same] at h2
        exact absurd h2 (by decide)
      · rw [put_other _ _ hdd] at h2
        exact c.c.req2 d h2
    · rw [ite_eq_right h0] at h2
      exact c.c.req2 d h2
  have htarget : CItem code (⟨dest, offAfter code it.pc o, e, none⟩ : Item) :=
    ⟨c.ent, reach_jump c.hv c.reach hop hd⟩
  rw [hpush] at h
  simp only [visitJump] at h
  split at h
  · omega
  · split at h
    · rename_i hchk
      rcases hlab with l | l
      · exact absurd l hchk.2.1
      · exact absurd l hchk.2.2
    · split at h
      · rename_i hji
        have hterm : (infoAt code it.pc).term = false := by
          unfold infoAt
          rw [hji]
          decide
        rw [← h]
        refine ⟨_, rfl, ?_, Nat.le_of_eq (phi_of (k := 2) (j := 0) rfl rfl rfl), rfl, c.pendLt⟩
        refine cvisit_core c.c c.ent c.reach rfl rfl rfl rfl ?_ hr1 hr2
          (fun _ _ _ _ hx => Or.inl hx) (fun _ _ _ hx => Or.inl hx) (fun _ hx => Or.inl hx)
          c.dem (fun _ _ hx => by cases hx)
        intro x hx
        rcases List.mem_cons.mp hx with h1 | h1
        · rw [h1]
          exact Or.inr ⟨c.ent, reach_fall c.hv c.reach c.lt hterm⟩
        · rcases List.mem_cons.mp h1 with h2 | h2
          · rw [h2]
            exact Or.inr htarget
          · exact Or.inl h2
      · rw [← h]
        refine ⟨_, rfl, ?_,
          Nat.le_trans (Nat.le_of_eq (phi_of (k := 1) (j := 0) rfl rfl rfl)) (by omega),
          rfl, c.pendLt⟩
        refine cvisit_core c.c c.ent c.reach rfl rfl rfl rfl ?_ hr1 hr2
          (fun _ _ _ _ hx => Or.inl hx) (fun _ _ _ hx => Or.inl hx) (fun _ hx => Or.inl hx)
          c.dem (fun _ _ hx => by cases hx)
        intro x hx
        rcases List.mem_cons.mp hx with h1 | h1
        · rw [h1]
          exact Or.inr htarget
        · exact Or.inl h1

theorem visitFall_complete {s : Notes} {it : Item} {o : Int} {e : Nat} {t : Table Nat}
    (c : CCtx code limit s it o e t) (hterm : (infoAt code it.pc).term = false) :
    CInv code (visitFall code (base s it o e t) it.pc (opAt code it.pc)
        (it.pc + (infoAt code it.pc).size) (offAfter code it.pc o) e) [] []
      ∧ phi code.size (visitFall code (base s it o e t) it.pc (opAt code it.pc)
        (it.pc + (infoAt code it.pc).size) (offAfter code it.pc o) e)
          ≤ phi code.size (base s it o e t) + 2
      ∧ (∀ d, code.size ≤ d → (visitFall code (base s it o e t) it.pc (opAt code it.pc)
        (it.pc + (infoAt code it.pc).size) (offAfter code it.pc o) e).pending d = []) := by
  simp only [visitFall]
  refine ⟨?_, Nat.le_trans (Nat.le_of_eq (phi_of (k := 1) (j := 0) rfl rfl rfl)) (by omega),
    c.pendLt⟩
  refine cvisit_core c.c c.ent c.reach rfl rfl rfl rfl ?_ c.c.req1 c.c.req2
    (fun _ _ _ _ hx => Or.inl hx) (fun _ _ _ hx => Or.inl hx) (fun _ hx => Or.inl hx)
    c.dem (fun _ _ hx => by cases hx)
  intro x hx
  rcases List.mem_cons.mp hx with h1 | h1
  · rw [h1]
    exact Or.inr ⟨c.ent, reach_fall c.hv c.reach c.lt hterm⟩
  · exact Or.inl h1

theorem visitTerm_complete {s : Notes} {it : Item} {o : Int} {e : Nat} {t : Table Nat}
    (c : CCtx code limit s it o e t) : CInv code (base s it o e t) [] [] :=
  cvisit_core c.c c.ent c.reach rfl rfl rfl rfl (fun _ hx => Or.inl hx) c.c.req1 c.c.req2
    (fun _ _ _ _ hx => Or.inl hx) (fun _ _ _ hx => Or.inl hx) (fun _ hx => Or.inl hx)
    c.dem (fun _ _ hx => by cases hx)

/-- The notes as a `RETURNSUB` is about to have its net settled. -/
def retBase (s : Notes) (it : Item) (o : Int) (e : Nat) (t : Table Nat) : Notes :=
  { base s it o e t with returning := put (base s it o e t).returning e true }

/-- A `RETURNSUB` is never rejected in valid code. -/
theorem visitReturn_complete {s : Notes} {it : Item} {o : Int} {e : Nat} {t : Table Nat}
    (c : CCtx code limit s it o e t) (hop : opAt code it.pc = RETURNSUB) {r : Option Notes}
    (h : resolve (budget code) (retBase s it o e t) [(e, offAfter code it.pc o)] = r) :
    ∃ s', r = some s' ∧ CInv code s' [] []
      ∧ phi code.size s' ≤ phi code.size (base s it o e t) + 2
      ∧ waiting code.size s' = waiting code.size s
      ∧ (∀ d, code.size ≤ d → s'.pending d = []) := by
  have hinfo : infoAt code it.pc = ⟨1, 0, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_returnsub
  have hoff : offAfter code it.pc o = o := by
    unfold offAfter
    rw [hinfo]
    simp
  have hretw : RetW code e o := retW_of_reach c.reach hop
  have hcP : CInv code (retBase s it o e t) [(e, offAfter code it.pc o)] [] := by
    refine cvisit_core c.c c.ent c.reach rfl rfl rfl rfl (fun _ hx => Or.inl hx) c.c.req1
      c.c.req2 (fun _ _ _ _ hx => Or.inl hx) (fun _ _ _ hx => Or.inl hx) ?_ c.dem ?_
    · intro e' he'
      by_cases hee : e' = e
      · rw [hee]
        exact Or.inr ⟨o, hretw⟩
      · left
        have he'' : put s.returning e true e' = true := he'
        rw [put_other _ _ hee] at he''
        exact he''
    · intro e' v hx
      have h1 : (e', v) = (e, offAfter code it.pc o) := List.mem_singleton.mp hx
      have h2 : e' = e := congrArg Prod.fst h1
      have h3 : v = offAfter code it.pc o := congrArg Prod.snd h1
      rw [h2, h3, hoff]
      exact ⟨c.ent, hretw⟩
  have hpsi : psi code.size (retBase s it o e t) [(e, offAfter code it.pc o)] ≤ budget code :=
    Nat.le_trans (psi_single_le code.size (retBase s it o e t) _) c.wb
  obtain ⟨s', hr, hc'⟩ := resolve_complete c.hv (budget code) (retBase s it o e t)
    [(e, offAfter code it.pc o)] hpsi hcP
  obtain ⟨m1, m2, m3⟩ := resolve_measure (n := code.size) (budget code)
    (retBase s it o e t) _ s' hr c.pendLt
  rw [hr] at h
  refine ⟨s', h.symm, hc', ?_, ?_, m3⟩
  · have e1 : phi code.size (retBase s it o e t) = phi code.size (base s it o e t) := rfl
    omega
  · have e2 : waiting code.size (retBase s it o e t) = waiting code.size s := rfl
    omega

/-- A first visit is never rejected in valid code. -/
theorem visit_complete (hv : Valid code limit) {s : Notes} {it : Item} {o : Int} {e : Nat}
    (hinv : Inv code limit s [] [it]) (hc : CInv code s [] [it])
    (hvis : s.visited it.pc = none) (hpc : it.pc < code.size)
    (hent : Ent code e) (hreach : Reach code e it.pc o)
    (hp : ∀ d, code.size ≤ d → s.pending d = [])
    (hb : 1 + code.size + waiting code.size s ≤ budget code) {r : Option Notes}
    (h : visit code limit (budget code) s it.pc o e it.push = r) :
    ∃ s', r = some s' ∧ CInv code s' [] []
      ∧ phi code.size s' + 1 ≤ phi code.size s
      ∧ waiting code.size s' = waiting code.size s
      ∧ (∀ d, code.size ≤ d → s'.pending d = []) := by
  have hitI := hinv.items it (List.mem_append_left _ (List.mem_singleton.mpr rfl))
  obtain ⟨a, ha⟩ := hent
  obtain ⟨t0, hw0, h10, _⟩ := hreach a ha
  have hre : Reachable code it.pc := ⟨t0, within_path ha.1 hw0, h10, hpc⟩
  simp only [visit] at h
  split at h
  · rename_i hc1
    rcases hc.req1 _ hc1.1 with l | l
    · exact absurd l hc1.2.1
    · exact absurd l hc1.2.2
  · rename_i hc1
    split at h
    · rename_i hc2
      exact absurd (hc.req2 _ hc2.1) hc2.2
    · rename_i hc2
      split at h
      · rename_i hraise
        have hn := raise_none hraise
        have hn1 : (((opcodeInfo (opAt code it.pc)).pops : Nat) : Int) - o
            > ((s.inputs e : Nat) : Int) := hn.1
        have hn2 : (((opcodeInfo (opAt code it.pc)).pops : Nat) : Int) - o > (limit : Int) := hn.2
        have hnn : ((((((opcodeInfo (opAt code it.pc)).pops : Nat) : Int) - o).toNat : Nat) : Int)
            = (((opcodeInfo (opAt code it.pc)).pops : Nat) : Int) - o :=
          Int.toNat_of_nonneg (by omega)
        have hd : DemW code e ((((opcodeInfo (opAt code it.pc)).pops : Nat) : Int) - o).toNat :=
          demW_of_reach hreach hpc hnn.symm
        have hle := demW_le hv ⟨a, ha⟩ hd
        omega
      · rename_i sr hraise
        obtain ⟨t, hsr, ht1, ht2, ht3, ht4⟩ := raise_spec hraise
        have hval := raise_val hraise
        have hq1 : s.required it.pc = 1 →
            opAt code it.pc = JUMPDEST ∨ opAt code it.pc = CALLDEST := by
          intro h1
          apply Classical.byContradiction
          intro hn
          exact hc1 ⟨h1, fun h => hn (Or.inl h), fun h => hn (Or.inr h)⟩
        have hq2 : s.required it.pc = 2 → opAt code it.pc = CALLDEST := by
          intro h2
          apply Classical.byContradiction
          intro hn
          exact hc2 ⟨h2, hn⟩
        subst hsr
        have c : CCtx code limit s it o e t :=
          { hv := hv, c := hc, vis := hvis, lt := hpc, ent := ⟨a, ha⟩, reach := hreach, re := hre
            push := by
              rcases hitI.push with h1 | h1 | h1
              · exact Or.inl h1
              · exact Or.inr (hq1 h1)
              · exact Or.inr (Or.inr (hq2 h1))
            dem := fun x hx => by
              rcases hval x with h1 | ⟨hxe, h1⟩
              · exact Or.inl h1
              · right
                rw [hxe]
                rw [hxe] at h1
                exact demW_of_reach hreach hpc h1.symm
            pendLt := hp
            wb := hb }
        have hbase := base_phi (n := code.size) (o := o) (e := e) (t := t) hpc hvis
        split at h
        · rename_i hcs
          obtain ⟨s', hs', hci, hphi, hwt, hpl⟩ := visitCall_complete c hcs h
          exact ⟨s', hs', hci, by omega, hwt, hpl⟩
        · split at h
          · rename_i hrs
            obtain ⟨s', hs', hci, hphi, hwt, hpl⟩ := visitReturn_complete c hrs h
            exact ⟨s', hs', hci, by omega, hwt, hpl⟩
          · split at h
            · rename_i hj
              obtain ⟨s', hs', hci, hphi, hwt, hpl⟩ := visitJump_complete c hj h
              exact ⟨s', hs', hci, by omega, hwt, hpl⟩
            · split at h
              · rename_i hterm
                obtain ⟨hci, hphi, hpl⟩ := visitFall_complete c hterm
                exact ⟨visitFall code (base s it o e t) it.pc (opAt code it.pc)
                  (it.pc + (infoAt code it.pc).size) (offAfter code it.pc o) e,
                  h.symm, hci, by omega, rfl, hpl⟩
              · exact ⟨base s it o e t, h.symm, visitTerm_complete c, by omega, rfl, hp⟩

end Ref
end EIP8337
