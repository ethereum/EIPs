import SigHash.Proof.Payload

/-!
# Proofs of the statements in `SigHash/Statements.lean`
-/

namespace SigHash

variable {H : Bytes → Bytes}

theorem payload_root_reduction {tx₁ tx₂ : FrameTx} {root : Bytes}
    (h₁ : payload_root H tx₁ = some root) (h₂ : payload_root H tx₂ = some root) :
    signed_content tx₁ = signed_content tx₂ ∨
    ∃ c : Collision H, payload_root_collision H tx₁ tx₂ = some c := by
  match hc : payload_root_collision H tx₁ tx₂ with
  | none => exact Or.inl (payload_root_inj h₁ h₂ hc)
  | some c => exact Or.inr ⟨c, rfl⟩

theorem compute_sig_hash_40_reduction {tx₁ tx₂ : FrameTx} {h : Bytes}
    (h₁ : compute_sig_hash_40 H tx₁ = some h) (h₂ : compute_sig_hash_40 H tx₂ = some h) :
    signed_content tx₁ = signed_content tx₂ ∨
    ∃ c : Collision H, collision H tx₁ tx₂ = some c := by
  match hc : collision H tx₁ tx₂ with
  | none =>
    simp only [collision, orElse_eq_none] at hc
    exact Or.inl (compute_sig_hash_40_inj h₁ h₂ hc.1 hc.2)
  | some c => exact Or.inr ⟨c, rfl⟩

theorem compute_sig_hash_40_of_signed_content {tx₁ tx₂ : FrameTx}
    (h : signed_content tx₁ = signed_content tx₂) :
    compute_sig_hash_40 H tx₁ = compute_sig_hash_40 H tx₂ := by
  simp only [compute_sig_hash_40, signing_preimage, payload_root_congr h]

theorem compute_sig_hash_40_isSome_iff (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) (tx : FrameTx) :
    (∃ h, compute_sig_hash_40 H tx = some h) ↔ tx.WellFormed := by
  rw [← payload_root_isSome_iff hH, compute_sig_hash_40, signing_preimage]
  cases payload_root H tx <;> simp

theorem signed_frame_eq_iff {frame₁ frame₂ : Frame} (h₁ : frame₁.WellFormed) :
    signed_frame frame₁ = signed_frame frame₂ ↔
      frame₁.mode = frame₂.mode ∧ frame₁.flags = frame₂.flags ∧ frame₁.target = frame₂.target ∧
      frame₁.limits = frame₂.limits ∧ frame₁.value = frame₂.value ∧
      if frame₁.mode = PROOF then
        ∃ «end», claim_length frame₁.data = some «end» ∧ claim_length frame₂.data = some «end» ∧
          frame₁.data.take «end» = frame₂.data.take «end» ∧
          (frame₁.data.drop «end»).length = (frame₂.data.drop «end»).length
      else frame₁.data = frame₂.data := by
  obtain ⟨d, hd₁⟩ : ∃ d, signed_data frame₁ = some d := by
    by_cases hp : frame₁.mode = PROOF
    · exact (signed_data_isSome_iff hp).2 (h₁.claim hp)
    · simp [signed_data, hp]
  have : signed_frame frame₁ = signed_frame frame₂ ↔ frame₁.mode = frame₂.mode ∧
      frame₁.flags = frame₂.flags ∧ frame₁.target = frame₂.target ∧
      frame₁.limits = frame₂.limits ∧ frame₁.value = frame₂.value ∧
      signed_data frame₁ = signed_data frame₂ := by
    cases hd₂ : signed_data frame₂ <;> simp [signed_frame, hd₁, hd₂]
  simp only [this, and_congr_right_iff]
  intro hm _ _ _ _
  split
  · rename_i hp
    constructor
    · intro hd
      obtain ⟨e₁, he₁, p₁, hp₁, heq⟩ := (signed_data_eq_some hp).1 hd₁
      obtain ⟨e₂, he₂, p₂, hp₂, rfl⟩ := (signed_data_eq_some (hm ▸ hp)).1 (hd ▸ hd₁)
      have := List.append_inj' heq ((to_bytes_length hp₁).trans (to_bytes_length hp₂).symm)
      grind [length_take_claim, to_bytes_inj]
    · grind [signed_data]
  · grind [signed_data]

end SigHash
