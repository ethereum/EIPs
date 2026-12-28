import EIP8337.SoundCall

/-!
# Soundness: the traversal keeps the invariant
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- What a jump asks of its destination: at least that it be a label. -/
theorem reqJump_spec (r : Table Nat) (dest : Nat) (hle : ∀ i, r i ≤ 2) :
    (∀ pc, (if r dest = 0 then put r dest 1 else r) pc = r pc
        ∨ (pc = dest ∧ r dest = 0 ∧ (if r dest = 0 then put r dest 1 else r) pc = 1))
    ∧ ((if r dest = 0 then put r dest 1 else r) dest = 1
        ∨ (if r dest = 0 then put r dest 1 else r) dest = 2) := by
  by_cases h0 : r dest = 0
  · rw [ite_eq_left h0]
    refine ⟨fun pc => ?_, Or.inl (put_same _ _ _)⟩
    by_cases hp : pc = dest
    · exact Or.inr ⟨hp, h0, by rw [hp, put_same]⟩
    · exact Or.inl (put_other _ _ hp)
  · rw [ite_eq_right h0]
    refine ⟨fun pc => Or.inl rfl, ?_⟩
    have := hle dest
    omega

theorem jump_core {s : Notes} {it : Item} {offset : Int} {entry : Nat} {t : Table Nat}
    (c : Ctx code limit s it offset entry t)
    (hop : opAt code it.pc = JUMP ∨ opAt code it.pc = JUMPI) {dest : Nat}
    (hdest : destination code it.pc = some dest) (hdlt : dest < code.size)
    (hlab : ∀ m, s.visited dest = some m →
      opAt code dest = JUMPDEST ∨ opAt code dest = CALLDEST)
    (hne : it.pc ≠ dest) {q : Table Nat}
    (hq : ∀ pc, q pc = s.required pc ∨ (pc = dest ∧ s.required dest = 0 ∧ q pc = 1))
    (hqd : q dest = 1 ∨ q dest = 2) {W : List Item}
    (hW1 : ∀ x, x ∈ s.work → x ∈ W)
    (hW2 : ({ pc := dest, offset := offAfter code it.pc offset, entry := entry,
              push := none } : Item) ∈ W)
    (hW3 : opAt code it.pc = JUMPI →
      ({ pc := it.pc + 1, offset := offAfter code it.pc offset, entry := entry,
         push := none } : Item) ∈ W)
    (hW4 : ∀ x, x ∈ W → x ∈ s.work
      ∨ x = { pc := dest, offset := offAfter code it.pc offset, entry := entry, push := none }
      ∨ x = { pc := it.pc + 1, offset := offAfter code it.pc offset, entry := entry,
              push := none }) :
    Inv code limit { base s it offset entry t with required := q, work := W } [] [] := by
  have hsize : (infoAt code it.pc).size = 1 := by
    rcases hop with h1 | h1 <;> (unfold infoAt; rw [h1]; decide)
  have hnp : isPush (opAt code it.pc) = false := by
    rcases hop with h1 | h1 <;> (rw [h1]; decide)
  have hdn : destination code (it.pc + 1) = none := by
    have h1 := destination_next c.instr c.valid
    rw [hsize] at h1
    simpa [hnp] using h1
  refine visit_core c.inv c.vis c.arr rfl rfl rfl rfl (fun _ h => h) c.mono c.lim c.inpLt
    (fun _ _ hx => hx) c.inv.parentsLt ?_ ?_ ?_ ?_ (fun _ _ hx => hx)
    (fun _ _ _ _ hx => Or.inl hx) hW1 ?_ ?_
  · intro pc h1
    show q pc = 1 ∨ q pc = 2
    rcases hq pc with h | ⟨_, _, h⟩
    · left
      rw [h]
      exact h1
    · exact Or.inl h
  · intro pc h2
    show q pc = 2
    rcases hq pc with h | ⟨hp, h0, _⟩
    · rw [h]
      exact h2
    · subst hp
      omega
  · intro pc
    show q pc ≤ 2
    rcases hq pc with h | ⟨_, _, h⟩
    · have := c.inv.reqLe pc
      omega
    · omega
  · intro pc m hm
    constructor
    · intro h1
      have h1' : q pc = 1 := h1
      rcases hq pc with h | ⟨hp, _, _⟩
      · exact (c.inv.marks pc m.1 m.2 hm).req1 (by rw [← h]; exact h1')
      · rw [hp] at hm ⊢
        exact hlab m hm
    · intro h2
      have h2' : q pc = 2 := h2
      rcases hq pc with h | ⟨_, _, h⟩
      · exact (c.inv.marks pc m.1 m.2 hm).req2 (by rw [← h]; exact h2')
      · omega
  · intro x hx
    rcases hW4 x hx with h | h | h
    · exact Or.inl h
    · rw [h]
      exact Or.inr ⟨c.ent, Or.inr hqd⟩
    · rw [h]
      exact Or.inr ⟨c.ent, Or.inl hdn.symm⟩
  · exact
      { lt := c.lt, instr := c.instr, valid := c.valid, ent := c.ent, pops := c.pops
        req1 := fun h1 => by
          have h1' : q it.pc = 1 := h1
          rcases hq it.pc with h | ⟨hp, _, _⟩
          · exact c.q1 (by rw [← h]; exact h1')
          · exact absurd hp hne
        req2 := fun h2 => by
          have h2' : q it.pc = 2 := h2
          rcases hq it.pc with h | ⟨hp, _, _⟩
          · exact c.q2 (by rw [← h]; exact h2')
          · exact absurd hp hne
        fall := fun ht => by
          rcases hop with h1 | h1
          · have hinfo : infoAt code it.pc = ⟨1, 1, 0, true⟩ := by
              unfold infoAt
              rw [h1]
              exact info_jump
            rw [hinfo] at ht
            simp at ht
          · rw [hsize]
            exact Or.inr ⟨_, hW3 h1, rfl, rfl, rfl⟩
        jump := fun _ => ⟨dest, hdest, hdlt, hqd, Or.inr ⟨_, hW2, rfl, rfl, rfl⟩⟩
        call := fun hc => by
          rcases hop with h1 | h1 <;> (rw [h1] at hc; exact absurd hc (by decide))
        ret := fun hr => by
          rcases hop with h1 | h1 <;> (rw [h1] at hr; exact absurd hr (by decide)) }

theorem visitJump_inv {s s' : Notes} {it : Item} {offset : Int} {entry : Nat} {t : Table Nat}
    (c : Ctx code limit s it offset entry t)
    (hop : opAt code it.pc = JUMP ∨ opAt code it.pc = JUMPI)
    (h : visitJump code (base s it offset entry t) (opAt code it.pc)
      (it.pc + (infoAt code it.pc).size) (offAfter code it.pc offset) entry it.push
        = some s') :
    Inv code limit s' [] [] := by
  have hsize : (infoAt code it.pc).size = 1 := by
    rcases hop with h1 | h1 <;> (unfold infoAt; rw [h1]; decide)
  rw [hsize] at h
  simp only [visitJump] at h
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
        have hlab : ∀ m, put s.visited it.pc (some (offset, entry)) dest = some m →
            opAt code dest = JUMPDEST ∨ opAt code dest = CALLDEST := by
          intro m hm
          apply Classical.byContradiction
          intro hn
          have hsome : ((base s it offset entry t).visited dest).isSome = true := by
            show (put s.visited it.pc (some (offset, entry)) dest).isSome = true
            rw [hm]
            rfl
          exact hchk ⟨hsome, fun h => hn (Or.inl h), fun h => hn (Or.inr h)⟩
        have hne : it.pc ≠ dest := by
          intro he
          have h1 := hlab (offset, entry) (by rw [← he, put_same])
          rw [← he] at h1
          rcases hop with a | a <;> rcases h1 with b | b <;>
            (rw [a] at b; exact absurd b (by decide))
        have hdest : destination code it.pc = some dest := by
          rcases c.push with h1 | h1 | h1
          · rw [← h1]
            exact hpush
          · rcases hop with a | a <;> (rw [a] at h1; exact absurd h1 (by decide))
          · rcases hop with a | a <;> (rw [a] at h1; exact absurd h1 (by decide))
        have hlab' : ∀ m, s.visited dest = some m →
            opAt code dest = JUMPDEST ∨ opAt code dest = CALLDEST :=
          fun m hm => hlab m (by rw [put_other _ _ (Ne.symm hne)]; exact hm)
        have hspec := reqJump_spec s.required dest c.inv.reqLe
        split at h
        · rename_i hji
          cases h
          exact jump_core c hop hdest hdlt hlab' hne hspec.1 hspec.2
            (fun _ hx => List.mem_cons_of_mem _ (List.mem_cons_of_mem _ hx))
            (List.mem_cons_of_mem _ (List.mem_cons.mpr (Or.inl rfl)))
            (fun _ => List.mem_cons.mpr (Or.inl rfl))
            (fun x hx => by
              rcases List.mem_cons.mp hx with h1 | h1
              · exact Or.inr (Or.inr h1)
              · rcases List.mem_cons.mp h1 with h2 | h2
                · exact Or.inr (Or.inl h2)
                · exact Or.inl h2)
        · rename_i hnji
          cases h
          exact jump_core c hop hdest hdlt hlab' hne hspec.1 hspec.2
            (fun _ hx => List.mem_cons_of_mem _ hx)
            (List.mem_cons.mpr (Or.inl rfl))
            (fun hji => absurd hji hnji)
            (fun x hx => by
              rcases List.mem_cons.mp hx with h1 | h1
              · exact Or.inr (Or.inl h1)
              · exact Or.inl h1)

theorem visitFall_inv {s : Notes} {it : Item} {offset : Int} {entry : Nat} {t : Table Nat}
    (c : Ctx code limit s it offset entry t)
    (hncs : ¬ opAt code it.pc = CALLSUB) (hnrs : ¬ opAt code it.pc = RETURNSUB)
    (hnj : ¬ (opAt code it.pc = JUMP ∨ opAt code it.pc = JUMPI)) :
    Inv code limit (visitFall code (base s it offset entry t) it.pc (opAt code it.pc)
      (it.pc + (infoAt code it.pc).size) (offAfter code it.pc offset) entry) [] [] := by
  simp only [visitFall]
  refine visit_core c.inv c.vis c.arr rfl rfl rfl rfl (fun _ h => h) c.mono c.lim c.inpLt
    (fun _ _ hx => hx) c.inv.parentsLt (fun _ h => Or.inl h) (fun _ h => h) c.inv.reqLe
    (fun pc m hm => ⟨(c.inv.marks pc m.1 m.2 hm).req1, (c.inv.marks pc m.1 m.2 hm).req2⟩)
    (fun _ _ hx => hx) (fun _ _ _ _ hx => Or.inl hx)
    (fun _ hx => List.mem_cons_of_mem _ hx) ?_ ?_
  · intro x hx
    rcases List.mem_cons.mp hx with h | h
    · rw [h]
      refine Or.inr ⟨c.ent, Or.inl ?_⟩
      show (if PUSH0 ≤ opAt code it.pc ∧ opAt code it.pc ≤ PUSH32
              then some (pushValue code it.pc) else none)
            = destination code (it.pc + (infoAt code it.pc).size)
      rw [destination_next c.instr c.valid]
      simp [isPush]
    · exact Or.inl h
  · exact
      { lt := c.lt, instr := c.instr, valid := c.valid, ent := c.ent, pops := c.pops
        req1 := c.q1
        req2 := c.q2
        fall := fun _ => Or.inr ⟨_, List.mem_cons.mpr (Or.inl rfl), rfl, rfl, rfl⟩
        jump := fun hj => absurd hj hnj
        call := fun hc => absurd hc hncs
        ret := fun hr => absurd hr hnrs }

theorem visitTerm_inv {s : Notes} {it : Item} {offset : Int} {entry : Nat} {t : Table Nat}
    (c : Ctx code limit s it offset entry t)
    (hncs : ¬ opAt code it.pc = CALLSUB) (hnrs : ¬ opAt code it.pc = RETURNSUB)
    (hnj : ¬ (opAt code it.pc = JUMP ∨ opAt code it.pc = JUMPI))
    (hterm : ¬ (infoAt code it.pc).term = false) :
    Inv code limit (base s it offset entry t) [] [] :=
  visit_core c.inv c.vis c.arr rfl rfl rfl rfl (fun _ h => h) c.mono c.lim c.inpLt
    (fun _ _ hx => hx) c.inv.parentsLt (fun _ h => Or.inl h) (fun _ h => h) c.inv.reqLe
    (fun pc m hm => ⟨(c.inv.marks pc m.1 m.2 hm).req1, (c.inv.marks pc m.1 m.2 hm).req2⟩)
    (fun _ _ hx => hx) (fun _ _ _ _ hx => Or.inl hx) (fun _ hx => hx)
    (fun _ hx => Or.inl hx)
    { lt := c.lt, instr := c.instr, valid := c.valid, ent := c.ent, pops := c.pops
      req1 := c.q1
      req2 := c.q2
      fall := fun ht => absurd ht hterm
      jump := fun hj => absurd hj hnj
      call := fun hc => absurd hc hncs
      ret := fun hr => absurd hr hnrs }

theorem visitReturn_inv {s s' : Notes} {it : Item} {offset : Int} {entry : Nat}
    {t : Table Nat} {fuel : Nat}
    (c : Ctx code limit s it offset entry t) (hop : opAt code it.pc = RETURNSUB)
    (h : resolve fuel
      { base s it offset entry t with
        returning := put (base s it offset entry t).returning entry true }
      [(entry, offAfter code it.pc offset)] = some s') :
    Inv code limit s' [] [] := by
  have hinfo : infoAt code it.pc = ⟨1, 0, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_returnsub
  have hoff : offAfter code it.pc offset = offset := by
    unfold offAfter
    rw [hinfo]
    simp
  rw [hoff] at h
  have hI : Inv code limit
      { base s it offset entry t with
        returning := put (base s it offset entry t).returning entry true }
      [(entry, offset)] [] := by
    refine visit_core c.inv c.vis c.arr rfl rfl rfl rfl ?_ c.mono c.lim c.inpLt
      (fun _ _ hx => hx) c.inv.parentsLt (fun _ h => Or.inl h) (fun _ h => h) c.inv.reqLe
      (fun pc m hm => ⟨(c.inv.marks pc m.1 m.2 hm).req1, (c.inv.marks pc m.1 m.2 hm).req2⟩)
      (fun _ _ hx => hx) (fun _ _ _ _ hx => Or.inl hx) (fun _ hx => hx)
      (fun _ hx => Or.inl hx) ?_
    · intro e he
      show put s.returning entry true e = true
      by_cases hee : e = entry
      · rw [hee, put_same]
      · rw [put_other _ _ hee]
        exact he
    · exact
        { lt := c.lt, instr := c.instr, valid := c.valid, ent := c.ent, pops := c.pops
          req1 := c.q1
          req2 := c.q2
          fall := fun ht => by
            rw [hinfo] at ht
            simp at ht
          jump := fun hj => by
            rcases hj with h1 | h1 <;> (rw [hop] at h1; exact absurd h1 (by decide))
          call := fun hc => by
            rw [hop] at hc
            exact absurd hc (by decide)
          ret := fun _ => ⟨put_same _ _ _, Or.inr (List.mem_singleton.mpr rfl)⟩ }
  exact (resolve_inv fuel _ _ s' hI h).1

/-- A first visit keeps the invariant. -/
theorem visit_inv {s s' : Notes} {it : Item} {offset : Int} {entry : Nat} {fuel : Nat}
    (hinv : Inv code limit s [] [it]) (hvis : s.visited it.pc = none)
    (harr : Arr code s it offset entry) (hlt : it.pc < code.size)
    (hins : Instruction code it.pc) (hval : (infoAt code it.pc).size ≠ 0)
    (hent : entry < code.size)
    (h : visit code limit fuel s it.pc offset entry it.push = some s') :
    Inv code limit s' [] [] := by
  have hit := hinv.items it (List.mem_append_left _ (List.mem_singleton.mpr rfl))
  simp only [visit] at h
  split at h
  · cases h
  · rename_i hc1
    split at h
    · cases h
    · rename_i hc2
      split at h
      · cases h
      · rename_i sr hraise
        obtain ⟨t, hsr, ht1, ht2, ht3, ht4⟩ := raise_spec hraise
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
        have c : Ctx code limit s it offset entry t :=
          { inv := hinv, vis := hvis, arr := harr, lt := hlt, instr := hins, valid := hval
            ent := hent, q1 := hq1, q2 := hq2
            push := by
              rcases hit.push with h1 | h1 | h1
              · exact Or.inl h1
              · exact Or.inr (hq1 h1)
              · exact Or.inr (Or.inr (hq2 h1))
            mono := ht1
            pops := ht2
            lim := fun e => by
              rcases ht3 e with h1 | h1
              · exact h1
              · rw [h1]
                exact hinv.lim e
            inpLt := fun e hne => by
              by_cases hteq : t e = s.inputs e
              · exact hinv.inputsLt e (by rw [← hteq]; exact hne)
              · rw [ht4 e hteq]
                exact hent }
        subst hsr
        split at h
        · rename_i hcs
          exact visitCall_inv c hcs h
        · rename_i hncs
          split at h
          · rename_i hrs
            exact visitReturn_inv c hrs h
          · rename_i hnrs
            split at h
            · rename_i hj
              exact visitJump_inv c hj h
            · rename_i hnj
              split at h
              · cases h
                exact visitFall_inv c hncs hnrs hnj
              · rename_i hterm
                cases h
                exact visitTerm_inv c hncs hnrs hnj hterm

/-- One step of the traversal keeps the invariant. -/
theorem step_inv {s s' : Notes} {it : Item} {fuel : Nat}
    (hinv : Inv code limit s [] [it]) (h : step code limit fuel s it = some s') :
    Inv code limit s' [] [] := by
  have hit := hinv.items it (List.mem_append_left _ (List.mem_singleton.mpr rfl))
  simp only [step] at h
  split at h
  · rename_i hgeq
    cases h
    exact inv_discharge hinv (Or.inl hgeq)
  · rename_i hlt
    split at h
    · cases h
    · rename_i hins
      have hins' : Instruction code it.pc := Classical.byContradiction hins
      split at h
      · cases h
      · rename_i hval
        split at h
        · cases h
        · rename_i s1 o1 e1 henter
          obtain ⟨hI1, harr, he1⟩ := enter_inv hinv hit.ent (by omega) henter
          split at h
          · rename_i o e hv
            split at h
            · rename_i hoe
              cases h
              exact inv_discharge hI1 (est_of_arr (by rw [hv, hoe.1, hoe.2]) harr)
            · cases h
          · rename_i hv
            exact visit_inv hI1 hv harr (by omega) hins' hval he1 h

/-- The traversal keeps the invariant, and ends with nothing waiting. -/
theorem run_inv {budget : Nat} : ∀ (fuel : Nat) (s s' : Notes),
    Inv code limit s [] [] → run code limit budget fuel s = some s' →
    Inv code limit s' [] [] ∧ s'.work = [] := by
  intro fuel
  induction fuel with
  | zero =>
    intro s s' hinv h
    rw [run] at h
    cases hw : s.work with
    | nil =>
      simp only [hw] at h
      cases h
      exact ⟨hinv, hw⟩
    | cons item work => simp [hw] at h
  | succ n ih =>
    intro s s' hinv h
    rw [run] at h
    cases hw : s.work with
    | nil =>
      simp only [hw] at h
      cases h
      exact ⟨hinv, hw⟩
    | cons item work =>
      simp only [hw] at h
      split at h
      · cases h
      · rename_i s2 hs
        have hI : Inv code limit { s with work := work } [] [item] :=
          inv_transfer hinv
            (grows_simple (fun _ _ h => h) rfl (fun _ => Nat.le_refl _) (fun _ _ h => h)
              (fun _ _ h => h) (fun _ h => h) (fun _ h => Or.inl h) (fun _ h => h)
              (fun _ _ h => h) (fun _ _ h => h) (fun _ h => h)
              (fun x hx => by
                have hx' : x ∈ s.work := hx
                rw [hw] at hx'
                exact Or.inl hx'))
            (fun _ _ _ h => Or.inl h)
            (fun pc m h => ⟨(hinv.marks pc m.1 m.2 h).req1, (hinv.marks pc m.1 m.2 h).req2⟩)
            (fun x hx => by
              have hx' : x ∈ item :: work := hx
              rw [← hw] at hx'
              exact Or.inl hx')
            (fun d _ _ _ h => Or.inl ⟨d, h⟩)
            hinv.lim hinv.inputsLt hinv.parentsLt hinv.reqLe
        exact ih s2 s' (step_inv hI hs) h

end Ref
end EIP8337
