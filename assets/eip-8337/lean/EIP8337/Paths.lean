import EIP8337.RecordValid
import EIP8337.Scan

/-!
# Facts about paths

Used by the proof that the reference algorithm is complete.
-/

namespace EIP8337
open Ann

theorem arrive_pc {code : Code} {j depth e entryDepth : Nat} {returnStack : List Return} :
    (arrive code j depth e entryDepth returnStack).pc = j := by
  unfold arrive
  split <;> rfl

theorem arrive_depth {code : Code} {j depth e entryDepth : Nat} {returnStack : List Return} :
    (arrive code j depth e entryDepth returnStack).depth = depth := by
  unfold arrive
  split <;> rfl

/-- A path that goes on from a path state is a path. -/
theorem within_path {code : Code} {a t : State} (ha : Path code a) (hw : Within code a t) :
    Path code t := by
  induction hw with
  | here => exact ha
  | step _ hst _ ih => exact Path.step ih hst

/-- Going on within `a`, then within a state whose return stack
extends `a`'s, is going on within `a`. -/
theorem within_trans {code : Code} {a b c : State} (hab : Within code a b)
    (hb : ∃ above, b.returnStack = above ++ a.returnStack) (hbc : Within code b c) :
    Within code a c := by
  induction hbc with
  | here => exact hab
  | step _ hst hsuf ih =>
    obtain ⟨above, hb'⟩ := hb
    obtain ⟨above', hu⟩ := hsuf
    exact Within.step ih hst ⟨above' ++ above, by rw [hu, hb', List.append_assoc]⟩

theorem scanList_head {code : Code} : ∀ (fuel j : Nat), 0 < fuel → j < code.size →
    j ∈ scanList code fuel j
  | 0, _, h, _ => by omega
  | fuel + 1, j, _, hj => by
    simp only [scanList, hj, ↓reduceIte]
    exact List.mem_cons.mpr (Or.inl rfl)

theorem scanList_next {code : Code} : ∀ (fuel i p : Nat), p ∈ scanList code fuel i →
    code.size ≤ fuel + i → p + width (opAt code p) < code.size →
    p + width (opAt code p) ∈ scanList code fuel i
  | 0, _, _, h, _, _ => by simp [scanList] at h
  | fuel + 1, i, p, h, hf, hn => by
    simp only [scanList] at h ⊢
    split at h
    · rename_i hi
      simp only [hi, ↓reduceIte]
      have hw := width_pos (opAt code i)
      rcases List.mem_cons.mp h with hpi | hp'
      · rw [hpi] at hn ⊢
        exact List.mem_cons_of_mem _ (scanList_head fuel _ (by omega) hn)
      · exact List.mem_cons_of_mem _ (scanList_next fuel _ p hp' (by omega) hn)
    · simp at h

/-- The scan stops at the instruction after an instruction. -/
theorem instruction_next {code : Code} {pc : Nat} (h : Instruction code pc)
    (hn : pc + width (opAt code pc) < code.size) :
    Instruction code (pc + width (opAt code pc)) :=
  scanList_next _ _ _ h (by omega) hn

theorem instruction_zero {code : Code} (hne : code.size ≠ 0) : Instruction code 0 :=
  scanList_head _ _ (by omega) (by omega)

/-- In valid code, a path inside the code is at an instruction, and so
is every return address it holds. -/
theorem path_instr {code : Code} {limit : Nat} (hv : Valid code limit) {s : State}
    (hs : Path code s) :
    (s.pc < code.size → Instruction code s.pc)
    ∧ ∀ f, f ∈ s.returnStack → f.address < code.size → Instruction code f.address := by
  induction hs with
  | first =>
    refine ⟨fun _ => instruction_zero hv.nonempty, ?_⟩
    intro f hf
    simp [start] at hf
  | @step s t hs hst ih =>
    obtain ⟨hi, hrs⟩ := ih
    cases hst with
    | fall hpc hterm =>
      refine ⟨?_, ?_⟩
      · intro hlt
        rw [arrive_pc] at hlt ⊢
        have hval := hv.c1 s.pc ⟨s, hs, rfl, hpc⟩
        have hw : (infoAt code s.pc).size = width (opAt code s.pc) :=
          size_eq_width _ (opAt_lt code s.pc) hval
        rw [hw] at hlt ⊢
        exact instruction_next (hi hpc) hlt
      · rw [arrive_returnStack]
        exact hrs
    | jump hop hdest =>
      have hpc := lt_of_jump hop
      obtain ⟨d, hd, _, hins, _⟩ := hv.c2 s.pc ⟨s, hs, rfl, hpc⟩ hop
      rw [hdest] at hd
      cases hd
      refine ⟨fun _ => by rw [arrive_pc]; exact hins, ?_⟩
      rw [arrive_returnStack]
      exact hrs
    | call hop hdest =>
      have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
      obtain ⟨d, hd, _, hins, _⟩ := hv.c3 s.pc ⟨s, hs, rfl, hpc⟩ hop
      rw [hdest] at hd
      cases hd
      refine ⟨fun _ => hins, ?_⟩
      intro f hf
      have hf' : f = _ ∨ f ∈ s.returnStack := List.mem_cons.mp hf
      rcases hf' with hf1 | hf2
      · intro hlt
        rw [hf1] at hlt ⊢
        have hw : width (opAt code s.pc) = 1 := by
          rw [hop]
          decide
        have h1 := instruction_next (hi hpc) (by rw [hw]; exact hlt)
        rw [hw] at h1
        exact h1
      · exact hrs f hf2
    | ret hop hfr =>
      rename_i f rest
      refine ⟨?_, ?_⟩
      · intro hlt
        rw [arrive_pc] at hlt ⊢
        exact hrs f (by rw [hfr]; exact List.mem_cons.mpr (Or.inl rfl)) hlt
      · rw [arrive_returnStack]
        intro g hg
        exact hrs g (by rw [hfr]; exact List.mem_cons_of_mem _ hg)

end EIP8337
