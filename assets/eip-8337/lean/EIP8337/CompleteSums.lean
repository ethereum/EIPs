import EIP8337.CompleteResolve

/-!
# Completeness: the measures under each change to the notes, and arriving
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

theorem sumTo_put_ge {α : Type} (F : α → Nat) (n : Nat) (t : Table α) {k : Nat} (v : α)
    (hk : n ≤ k) : sumTo n (fun i => F (put t k v i)) = sumTo n (fun i => F (t i)) :=
  sumTo_congr n (fun i hi => by
    show F (put t k v i) = F (t i)
    rw [put_other _ _ (by omega)])

theorem sumTo_put_append {α : Type} (n : Nat) (t : Table (List α)) {k : Nat} (y : α)
    (hk : k < n) :
    sumTo n (fun i => (put t k (t k ++ [y]) i).length) = sumTo n (fun i => (t i).length) + 1 := by
  have h : sumTo n (fun i => (put t k (t k ++ [y]) i).length) + (t k).length
      = sumTo n (fun i => (t i).length) + (put t k (t k ++ [y]) k).length :=
    sumTo_update n hk (fun i hi => by
      show (put t k (t k ++ [y]) i).length = (t i).length
      rw [put_other _ _ hi])
  have h2 : (put t k (t k ++ [y]) k).length = (t k).length + 1 := by
    rw [put_same]
    simp
  omega

theorem sumTo_put_nil {α : Type} (n : Nat) (t : Table (List α)) {k : Nat} (hk : k < n) :
    sumTo n (fun i => (put t k [] i).length) + (t k).length = sumTo n (fun i => (t i).length) := by
  have h : sumTo n (fun i => (put t k [] i).length) + (t k).length
      = sumTo n (fun i => (t i).length) + (put t k [] k).length :=
    sumTo_update n hk (fun i hi => by
      show (put t k [] i).length = (t i).length
      rw [put_other _ _ hi])
  have h2 : (put t k ([] : List α) k).length = 0 := by
    rw [put_same]
    rfl
  omega

theorem sumTo_mark (n : Nat) (vis : Table (Option (Int × Nat))) {pc : Nat} (m : Int × Nat)
    (hpc : pc < n) (hnone : vis pc = none) :
    sumTo n (fun i => if (put vis pc (some m) i).isNone then 3 else 0) + 3
      = sumTo n (fun i => if (vis i).isNone then 3 else 0) := by
  have h : sumTo n (fun i => if (put vis pc (some m) i).isNone then 3 else 0)
        + (if (vis pc).isNone then 3 else 0)
      = sumTo n (fun i => if (vis i).isNone then 3 else 0)
        + (if (put vis pc (some m) pc).isNone then 3 else 0) :=
    sumTo_update n hpc (fun i hi => by
      show (if (put vis pc (some m) i).isNone then 3 else 0) = _
      rw [put_other _ _ hi])
  have h1 : (if (vis pc).isNone then 3 else 0) = 3 := by
    rw [hnone]
    rfl
  have h2 : (if (put vis pc (some m) pc).isNone then 3 else 0) = 0 := by
    rw [put_same]
    rfl
  omega

theorem sumTo_indicator_le (c : Nat → Bool) (f : Nat → Nat) : ∀ (n : Nat),
    sumTo n (fun i => if c i = true then 1 + f i else 0) ≤ n + sumTo n f
  | 0 => Nat.le_refl _
  | n + 1 => by
    simp only [sumTo]
    have h := sumTo_indicator_le c f n
    split <;> omega

/-- Settling one net needs at most this many steps. -/
theorem psi_single_le (n : Nat) (s : Notes) (x : Nat × Int) :
    psi n s [x] ≤ 1 + n + waiting n s := by
  unfold psi waiting
  have h := sumTo_indicator_le (fun e => (s.net e).isNone) (fun e => (s.enterParents e).length) n
  simp only [List.length_singleton]
  omega

/-- Recording a net leaves the measures as they were. -/
theorem setNet_measure {n : Nat} {s : Notes} {e : Nat} {v : Int}
    (hp : ∀ d, n ≤ d → s.pending d = []) :
    phi n (setNet s e v) = phi n s ∧ waiting n (setNet s e v) = waiting n s
      ∧ (∀ d, n ≤ d → (setNet s e v).pending d = []) := by
  have hw : (setNet s e v).work.length = (s.pending e).length + s.work.length := by
    rw [setNet_work]
    simp
  have hu : unvisited n (setNet s e v) = unvisited n s := rfl
  have hpc : pendingCount n (setNet s e v) + (s.pending e).length = pendingCount n s := by
    show sumTo n (fun d => (put s.pending e [] d).length) + (s.pending e).length
      = sumTo n (fun d => (s.pending d).length)
    by_cases he : e < n
    · exact sumTo_put_nil n s.pending he
    · rw [sumTo_put_ge List.length n s.pending [] (by omega), hp e (by omega)]
      rfl
  refine ⟨?_, rfl, ?_⟩
  · unfold phi
    rw [hw, hu]
    omega
  · intro d hd
    rw [setNet_pending]
    by_cases hde : d = e
    · rw [hde, put_same]
    · rw [put_other _ _ hde]
      exact hp d hd

theorem resolve_measure {n : Nat} : ∀ (fuel : Nat) (s : Notes) (T : Todo) (s' : Notes),
    resolve fuel s T = some s' → (∀ d, n ≤ d → s.pending d = []) →
    phi n s' = phi n s ∧ waiting n s' = waiting n s ∧ (∀ d, n ≤ d → s'.pending d = [])
  | _, s, [], s', h, hp => by
    have h1 : s = s' := by simpa [resolve] using h
    rw [← h1]
    exact ⟨rfl, rfl, hp⟩
  | 0, s, (e, v) :: rest, s', h, _ => by
    simp [resolve] at h
  | fuel + 1, s, (e, v) :: rest, s', h, hp => by
    simp only [resolve] at h
    cases hn : s.net e with
    | some w =>
      simp only [hn] at h
      by_cases hwv : w = v
      · simp only [hwv, ↓reduceIte] at h
        exact resolve_measure fuel s rest s' h hp
      · simp [hwv] at h
    | none =>
      simp only [hn] at h
      obtain ⟨m1, m2, m3⟩ := setNet_measure (e := e) (v := v) hp
      obtain ⟨r1, r2, r3⟩ := resolve_measure fuel _ _ s' h m3
      exact ⟨by rw [r1, m1], by rw [r2, m2], r3⟩

end Ref
end EIP8337
