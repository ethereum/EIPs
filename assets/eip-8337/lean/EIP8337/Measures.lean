import EIP8337.Sound

/-!
# Measures

How much the reference algorithm still has to do, counted from its
notes.  Used to show that its step budgets never run out.
-/

namespace EIP8337
namespace Ref

/-- The sum of `f` over the positions below `n`. -/
def sumTo : Nat → (Nat → Nat) → Nat
  | 0, _ => 0
  | n + 1, f => sumTo n f + f n

theorem sumTo_congr {f g : Nat → Nat} : ∀ (n : Nat), (∀ i, i < n → f i = g i) →
    sumTo n f = sumTo n g
  | 0, _ => rfl
  | n + 1, h => by
    simp only [sumTo]
    rw [sumTo_congr n (fun i hi => h i (by omega)), h n (by omega)]

theorem sumTo_le {f g : Nat → Nat} : ∀ (n : Nat), (∀ i, i < n → f i ≤ g i) →
    sumTo n f ≤ sumTo n g
  | 0, _ => Nat.le_refl _
  | n + 1, h => by
    simp only [sumTo]
    have h1 := sumTo_le n (fun i hi => h i (by omega))
    have h2 := h n (by omega)
    omega

/-- Changing `f` at one position below `n` changes the sum by that much. -/
theorem sumTo_update {f g : Nat → Nat} {k : Nat} : ∀ (n : Nat), k < n →
    (∀ i, i ≠ k → g i = f i) → sumTo n g + f k = sumTo n f + g k
  | 0, hk, _ => by omega
  | n + 1, hk, h => by
    simp only [sumTo]
    by_cases hkn : k = n
    · have h1 : sumTo n g = sumTo n f := sumTo_congr n (fun i hi => h i (by omega))
      rw [h1, hkn]
      omega
    · have h1 := sumTo_update n (by omega) h
      have h2 : g n = f n := h n (fun he => hkn he.symm)
      omega

/-- Three for each instruction not yet visited. -/
def unvisited (n : Nat) (s : Notes) : Nat :=
  sumTo n (fun pc => if (s.visited pc).isNone then 3 else 0)

/-- The return points waiting on a callee's net. -/
def pendingCount (n : Nat) (s : Notes) : Nat :=
  sumTo n (fun d => (s.pending d).length)

/-- The entrances waiting for the entered entry's net. -/
def waiting (n : Nat) (s : Notes) : Nat :=
  sumTo n (fun j => (s.enterParents j).length)

/-- What the traversal has left to do. -/
def phi (n : Nat) (s : Notes) : Nat :=
  s.work.length + unvisited n s + pendingCount n s

/-- What settling nets has left to do. -/
def psi (n : Nat) (s : Notes) (T : List (Nat × Int)) : Nat :=
  T.length + sumTo n (fun e => if (s.net e).isNone then 1 + (s.enterParents e).length else 0)

end Ref
end EIP8337
