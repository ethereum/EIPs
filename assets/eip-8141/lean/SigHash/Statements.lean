import SigHash.Collision

/-!
# Statements

`H` is any function from byte strings to byte strings.
`hH` assumes that its outputs have `BYTES_PER_CHUNK` bytes, like those of SHAKE256/320.

The proofs are in `SigHash/Proof/Theorems.lean`.
`lake comparator` checks that the theorems there have these statements.
-/

namespace SigHash

variable {H : Bytes → Bytes}

/-- The same payload root means the same signed content, unless a collision is found. -/
theorem payload_root_reduction {tx₁ tx₂ : FrameTx} {root : Bytes}
    (h₁ : payload_root H tx₁ = some root) (h₂ : payload_root H tx₂ = some root) :
    signed_content tx₁ = signed_content tx₂ ∨
    ∃ c : Collision H, payload_root_collision H tx₁ tx₂ = some c := sorry

/-- The same `compute_sig_hash_40` means the same signed content, unless a collision is found. -/
theorem compute_sig_hash_40_reduction {tx₁ tx₂ : FrameTx} {h : Bytes}
    (h₁ : compute_sig_hash_40 H tx₁ = some h) (h₂ : compute_sig_hash_40 H tx₂ = some h) :
    signed_content tx₁ = signed_content tx₂ ∨
    ∃ c : Collision H, collision H tx₁ tx₂ = some c := sorry

/-- Transactions with the same signed content have the same signature hash, or both have none. -/
theorem compute_sig_hash_40_of_signed_content {tx₁ tx₂ : FrameTx}
    (h : signed_content tx₁ = signed_content tx₂) :
    compute_sig_hash_40 H tx₁ = compute_sig_hash_40 H tx₂ := sorry

/-- A transaction has a signature hash exactly if it is `WellFormed`. -/
theorem compute_sig_hash_40_isSome_iff (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) (tx : FrameTx) :
    (∃ h, compute_sig_hash_40 H tx = some h) ↔ tx.WellFormed := sorry

/-- Well-formed frames have the same signed content exactly if only same-length proofs differ. -/
theorem signed_frame_eq_iff {frame₁ frame₂ : Frame} (h₁ : frame₁.WellFormed) :
    signed_frame frame₁ = signed_frame frame₂ ↔
      frame₁.mode = frame₂.mode ∧ frame₁.flags = frame₂.flags ∧ frame₁.target = frame₂.target ∧
      frame₁.limits = frame₂.limits ∧ frame₁.value = frame₂.value ∧
      if frame₁.mode = PROOF then
        ∃ «end», claim_length frame₁.data = some «end» ∧ claim_length frame₂.data = some «end» ∧
          frame₁.data.take «end» = frame₂.data.take «end» ∧
          (frame₁.data.drop «end»).length = (frame₂.data.drop «end»).length
      else frame₁.data = frame₂.data := sorry

end SigHash
