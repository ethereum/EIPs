import EIP8337.BridgeLift
import EIP8337.Complete

/-!
# The reference algorithm is sound and complete

The three theorems, about the constraints as `Spec.lean` states them
and the reference algorithm as `Algorithm.lean` gives it.
-/

namespace EIP8337

/-- **Sound.**  If the reference algorithm accepts a code, the code is
valid. -/
theorem sound (code : Code) (limit : Nat) (h : Ref.validate code limit = true) :
    Valid code limit :=
  (valid_iff code limit).mpr (Ref.sound code limit h)

/-- **Complete.**  If a code is valid, the reference algorithm accepts
it. -/
theorem complete (code : Code) (limit : Nat) (h : Valid code limit) :
    Ref.validate code limit = true :=
  Ref.complete code limit ((valid_iff code limit).mp h)

/-- The reference algorithm accepts a code if and only if the code is
valid. -/
theorem validate_iff (code : Code) (limit : Nat) :
    Ref.validate code limit = true ↔ Valid code limit :=
  ⟨sound code limit, complete code limit⟩

#print axioms sound
#print axioms complete
#print axioms validate_iff

end EIP8337
