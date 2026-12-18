import EIP8337.Basic

/-!
# Facts about the scan

*Instructions* do not overlap, so the `PUSH` immediately before an
instruction, if there is one, is the instruction that falls through
to it.
-/

namespace EIP8337

theorem opAt_lt (code : Code) (pc : Nat) : opAt code pc < 256 := by
  unfold opAt
  split
  · have := UInt8.toNat_lt code[pc]
    omega
  · omega

set_option maxRecDepth 1000000 in
/-- A valid opcode's size is the step of the scan. -/
theorem size_eq_width :
    ∀ op, op < 256 → (opcodeInfo op).size ≠ 0 → (opcodeInfo op).size = width op := by
  decide

theorem width_pos (op : Nat) : 1 ≤ width op := by
  unfold width
  omega

theorem width_le (op : Nat) : width op ≤ 33 := by
  unfold width
  split <;> (simp only [PUSH0, PUSH32] at *; omega)

theorem scanList_ge {code : Code} :
    ∀ (fuel i p : Nat), p ∈ scanList code fuel i → i ≤ p
  | 0, _, _, h => by simp [scanList] at h
  | fuel + 1, i, p, h => by
    simp only [scanList] at h
    split at h
    · rcases List.mem_cons.mp h with rfl | h'
      · exact Nat.le_refl _
      · have := scanList_ge fuel _ p h'
        omega
    · simp at h

/-- Instructions do not overlap: the next one the scan stops at is past
the whole of this one. -/
theorem scanList_gap {code : Code} :
    ∀ (fuel i q p : Nat), q ∈ scanList code fuel i → p ∈ scanList code fuel i →
      q < p → q + width (opAt code q) ≤ p
  | 0, _, _, _, h, _, _ => by simp [scanList] at h
  | fuel + 1, i, q, p, hq, hp, hlt => by
    simp only [scanList] at hq hp
    split at hq
    · rename_i hi
      simp only [hi, ↓reduceIte] at hp
      rcases List.mem_cons.mp hq with hqi | hq'
      · rcases List.mem_cons.mp hp with hpi | hp'
        · omega
        · have := scanList_ge fuel _ p hp'
          rw [hqi]
          exact this
      · have hq2 := scanList_ge fuel _ q hq'
        rcases List.mem_cons.mp hp with hpi | hp'
        · omega
        · exact scanList_gap fuel _ q p hq' hp' hlt
    · simp at hq

theorem instruction_gap {code : Code} {q p : Nat} (hq : Instruction code q)
    (hp : Instruction code p) (hlt : q < p) : q + width (opAt code q) ≤ p :=
  scanList_gap _ _ _ _ hq hp hlt

theorem findSome_range_none {α : Type} {f : Nat → Option α} {n : Nat}
    (h : ∀ j, j < n → f j = none) : (List.range n).findSome? f = none := by
  rw [List.findSome?_eq_none_iff]
  intro x hx
  exact h x (List.mem_range.mp hx)

theorem findSome_range_unique {α : Type} {f : Nat → Option α} {v : α} :
    ∀ (n k : Nat), k < n → f k = some v → (∀ j, j < n → j ≠ k → f j = none) →
      (List.range n).findSome? f = some v
  | 0, _, hk, _, _ => by omega
  | n + 1, k, hk, hv, hu => by
    rw [List.range_succ, List.findSome?_append]
    by_cases hkn : k = n
    · subst hkn
      rw [findSome_range_none (fun j hj => hu j (by omega) (by omega))]
      simp [hv]
    · rw [findSome_range_unique n k (by omega) hv (fun j hj hjk => hu j (by omega) hjk)]
      simp

/-- Nothing is immediately before the first instruction. -/
theorem destination_zero (code : Code) : destination code 0 = none := by
  unfold destination
  apply findSome_range_none
  intro j _
  simp

/-- The `PUSH` immediately before the instruction after `pc` is the
instruction at `pc`, if that is a `PUSH`; and otherwise there is none. -/
theorem destination_next {code : Code} {pc : Nat} (hi : Instruction code pc)
    (hv : (infoAt code pc).size ≠ 0) :
    destination code (pc + (infoAt code pc).size)
      = if isPush (opAt code pc) = true then some (pushValue code pc) else none := by
  have hw : (infoAt code pc).size = width (opAt code pc) :=
    size_eq_width _ (opAt_lt code pc) hv
  rw [hw]
  have hw1 := width_pos (opAt code pc)
  have hw33 := width_le (opAt code pc)
  unfold destination
  by_cases hp : isPush (opAt code pc) = true
  · rw [ite_eq_left hp]
    apply findSome_range_unique 33 (width (opAt code pc) - 1) (by omega)
    · dsimp only
      have e : pc + width (opAt code pc) - (width (opAt code pc) - 1 + 1) = pc := by omega
      rw [e]
      rw [ite_eq_left ⟨by omega, hi, hp, by omega⟩]
    · intro j hj hjk
      dsimp only
      rw [ite_eq_right]
      rintro ⟨h1, h2, _, h4⟩
      rcases Nat.lt_trichotomy (pc + width (opAt code pc) - (j + 1)) pc with h | h | h
      · have := instruction_gap h2 hi h
        omega
      · omega
      · have := instruction_gap hi h2 h
        omega
  · rw [ite_eq_right hp]
    have hp' : ¬ (PUSH0 ≤ opAt code pc ∧ opAt code pc ≤ PUSH32) := by
      simpa [isPush] using hp
    have hW : width (opAt code pc) = 1 := by
      unfold width
      split
      · rename_i h
        exact absurd ⟨by omega, h.2⟩ hp'
      · rfl
    apply findSome_range_none
    intro j hj
    dsimp only
    rw [ite_eq_right]
    rintro ⟨h1, h2, h3, h4⟩
    rcases Nat.lt_trichotomy (pc + width (opAt code pc) - (j + 1)) pc with h | h | h
    · have := instruction_gap h2 hi h
      omega
    · rw [h] at h3
      exact hp h3
    · omega

end EIP8337
