import EIP8337.SoundVisit

/-!
# Soundness: each kind of instruction, one step, and the traversal
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- The notes once the instruction in hand is marked and its entry's
demand raised to `t`. -/
def base (s : Notes) (it : Item) (offset : Int) (entry : Nat) (t : Table Nat) : Notes :=
  { s with visited := put s.visited it.pc (some (offset, entry)), inputs := t }

/-- What is known when a first visit reaches the instruction's own kind. -/
structure Ctx (code : Code) (limit : Nat) (s : Notes) (it : Item) (offset : Int)
    (entry : Nat) (t : Table Nat) : Prop where
  inv : Inv code limit s [] [it]
  vis : s.visited it.pc = none
  arr : Arr code s it offset entry
  lt : it.pc < code.size
  instr : Instruction code it.pc
  valid : (infoAt code it.pc).size ≠ 0
  ent : entry < code.size
  q1 : s.required it.pc = 1 → opAt code it.pc = JUMPDEST ∨ opAt code it.pc = CALLDEST
  q2 : s.required it.pc = 2 → opAt code it.pc = CALLDEST
  push : it.push = destination code it.pc
    ∨ opAt code it.pc = JUMPDEST ∨ opAt code it.pc = CALLDEST
  mono : ∀ e, s.inputs e ≤ t e
  pops : ((infoAt code it.pc).pops : Int) - offset ≤ (t entry : Int)
  lim : ∀ e, t e ≤ limit
  inpLt : ∀ e, t e ≠ 0 → e < code.size

theorem put_le {r : Table Nat} {k v b : Nat} (hv : v ≤ b) (hr : ∀ i, r i ≤ b) :
    ∀ i, put r k v i ≤ b := by
  intro i
  by_cases h : i = k
  · rw [h, put_same]
    exact hv
  · rw [put_other _ _ h]
    exact hr i

theorem put2_r1 {r : Table Nat} {k : Nat} :
    ∀ i, r i = 1 → put r k 2 i = 1 ∨ put r k 2 i = 2 := by
  intro i h
  by_cases hi : i = k
  · right
    rw [hi, put_same]
  · left
    rw [put_other _ _ hi]
    exact h

theorem put2_r2 {r : Table Nat} {k : Nat} : ∀ i, r i = 2 → put r k 2 i = 2 := by
  intro i h
  by_cases hi : i = k
  · rw [hi, put_same]
  · rw [put_other _ _ hi]
    exact h

theorem visitCall_inv {s s' : Notes} {it : Item} {offset : Int} {entry : Nat} {t : Table Nat}
    (c : Ctx code limit s it offset entry t) (hop : opAt code it.pc = CALLSUB)
    (h : visitCall code (base s it offset entry t) (it.pc + (infoAt code it.pc).size)
      (offAfter code it.pc offset) entry it.push = some s') :
    Inv code limit s' [] [] := by
  have hinfo : infoAt code it.pc = ⟨1, 1, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_callsub
  have hdn : destination code (it.pc + 1) = none := by
    have h1 := destination_next c.instr c.valid
    rw [hinfo] at h1
    simpa [hop, isPush, CALLSUB, PUSH0, PUSH32] using h1
  rw [hinfo] at h
  simp only [visitCall] at h
  split at h
  · cases h
  · rename_i dest hpush
    split at h
    · cases h
    · rename_i hdl
      split at h
      · cases h
      · rename_i hchk
        have hdlt : dest < code.size := by omega
        have hcd : ∀ m, put s.visited it.pc (some (offset, entry)) dest = some m →
            opAt code dest = CALLDEST := by
          intro m hm
          apply Classical.byContradiction
          intro hne
          have hsome : ((base s it offset entry t).visited dest).isSome = true := by
            show (put s.visited it.pc (some (offset, entry)) dest).isSome = true
            rw [hm]
            rfl
          exact hchk ⟨hsome, hne⟩
        have hne : it.pc ≠ dest := by
          intro he
          have h1 := hcd (offset, entry) (by rw [← he, put_same])
          rw [← he, hop] at h1
          exact absurd h1 (by decide)
        have hdest : destination code it.pc = some dest := by
          rcases c.push with h1 | h1 | h1
          · rw [← h1]
            exact hpush
          · rw [hop] at h1
            exact absurd h1 (by decide)
          · rw [hop] at h1
            exact absurd h1 (by decide)
        have hreq : ∀ pc m, s.visited pc = some m →
            (put s.required dest 2 pc = 1 → opAt code pc = JUMPDEST ∨ opAt code pc = CALLDEST)
            ∧ (put s.required dest 2 pc = 2 → opAt code pc = CALLDEST) := by
          intro pc m hm
          by_cases hp : pc = dest
          · have hcdd : opAt code dest = CALLDEST :=
              hcd m (by rw [put_other _ _ (Ne.symm hne), ← hp]; exact hm)
            rw [hp]
            exact ⟨fun _ => Or.inr hcdd, fun _ => hcdd⟩
          · rw [put_other _ _ hp]
            exact ⟨(c.inv.marks pc m.1 m.2 hm).req1, (c.inv.marks pc m.1 m.2 hm).req2⟩
        have hq1 : put s.required dest 2 it.pc = 1 →
            opAt code it.pc = JUMPDEST ∨ opAt code it.pc = CALLDEST := by
          rw [put_other _ _ hne]
          exact c.q1
        have hq2 : put s.required dest 2 it.pc = 2 → opAt code it.pc = CALLDEST := by
          rw [put_other _ _ hne]
          exact c.q2
        split at h
        · rename_i v hv
          cases h
          refine visit_core c.inv c.vis c.arr rfl rfl rfl rfl (fun _ h => h) c.mono c.lim c.inpLt
            (fun _ _ hx => mem_put_append_old hx) ?_ put2_r1 put2_r2
            (put_le (Nat.le_refl 2) c.inv.reqLe) hreq (fun _ _ hx => hx)
            (fun _ _ _ _ hx => Or.inl hx)
            (fun _ hx => List.mem_cons_of_mem _ (List.mem_cons_of_mem _ hx)) ?_ ?_
          · intro j p d hx
            rcases mem_put_append_cases hx with h1 | ⟨_, h1⟩
            · exact c.inv.parentsLt j p d h1
            · have hp : p = entry := congrArg Prod.fst h1
              rw [hp]
              exact c.ent
          · intro x hx
            rcases List.mem_cons.mp hx with h1 | h1
            · rw [h1]
              exact Or.inr ⟨c.ent, Or.inl hdn.symm⟩
            · rcases List.mem_cons.mp h1 with h2 | h2
              · rw [h2]
                exact Or.inr ⟨hdlt, Or.inr (Or.inr (put_same _ _ _))⟩
              · exact Or.inl h2
          · exact
              { lt := c.lt, instr := c.instr, valid := c.valid, ent := c.ent, pops := c.pops
                req1 := hq1
                req2 := hq2
                fall := fun ht => by
                  rw [hinfo] at ht
                  simp at ht
                jump := fun hj => by
                  rcases hj with h1 | h1 <;> (rw [hop] at h1; exact absurd h1 (by decide))
                call := fun _ => by
                  refine ⟨dest, hdest, hdlt, put_same _ _ _, mem_put_append_new,
                    Or.inr ⟨{ pc := dest, offset := 0, entry := dest, push := none },
                      List.mem_cons_of_mem _ (List.mem_cons.mpr (Or.inl rfl)), rfl, rfl, rfl⟩, ?_⟩
                  unfold CallRet
                  simp only [hv]
                  exact Or.inr ⟨_, List.mem_cons.mpr (Or.inl rfl), rfl, rfl, rfl⟩
                ret := fun hr => by
                  rw [hop] at hr
                  exact absurd hr (by decide) }
        · rename_i hv
          cases h
          refine visit_core c.inv c.vis c.arr rfl rfl rfl rfl (fun _ h => h) c.mono c.lim c.inpLt
            (fun _ _ hx => mem_put_append_old hx) ?_ put2_r1 put2_r2
            (put_le (Nat.le_refl 2) c.inv.reqLe) hreq (fun _ _ hx => mem_put_append_old hx)
            ?_ (fun _ hx => List.mem_cons_of_mem _ hx) ?_ ?_
          · intro j p d hx
            rcases mem_put_append_cases hx with h1 | ⟨_, h1⟩
            · exact c.inv.parentsLt j p d h1
            · have hp : p = entry := congrArg Prod.fst h1
              rw [hp]
              exact c.ent
          · intro d r o c' hx
            rcases mem_put_append_cases hx with h1 | ⟨_, h1⟩
            · exact Or.inl h1
            · have hr : r = it.pc + 1 := congrArg Prod.fst h1
              have hc' : c' = entry := congrArg (fun x => x.2.2) h1
              rw [hr, hc']
              exact Or.inr ⟨hdn, c.ent⟩
          · intro x hx
            rcases List.mem_cons.mp hx with h1 | h1
            · rw [h1]
              exact Or.inr ⟨hdlt, Or.inr (Or.inr (put_same _ _ _))⟩
            · exact Or.inl h1
          · exact
              { lt := c.lt, instr := c.instr, valid := c.valid, ent := c.ent, pops := c.pops
                req1 := hq1
                req2 := hq2
                fall := fun ht => by
                  rw [hinfo] at ht
                  simp at ht
                jump := fun hj => by
                  rcases hj with h1 | h1 <;> (rw [hop] at h1; exact absurd h1 (by decide))
                call := fun _ => by
                  refine ⟨dest, hdest, hdlt, put_same _ _ _, mem_put_append_new,
                    Or.inr ⟨{ pc := dest, offset := 0, entry := dest, push := none },
                      List.mem_cons.mpr (Or.inl rfl), rfl, rfl, rfl⟩, ?_⟩
                  unfold CallRet
                  simp only [hv]
                  exact mem_put_append_new
                ret := fun hr => by
                  rw [hop] at hr
                  exact absurd hr (by decide) }

end Ref
end EIP8337
