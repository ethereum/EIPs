import SigHash.Model

/-!
# What the signature hash covers

`signed_content` has every field of the transaction and of its frames.
Each proof is replaced by its length.
The signature hash also covers the shape, through `active_fields` and the union selectors.
The shape is the same for every `FrameTx`.

`WellFormed` describes the transactions that have a signature hash.
-/

namespace SigHash

/-- A frame's `data` as it is signed, with the proof of a `PROOF` frame replaced by its length. -/
def signed_data (frame : Frame) : Option Bytes :=
  if frame.mode = PROOF then do
    let «end» ← claim_length frame.data
    let proof := frame.data.drop «end»
    some (frame.data.take «end» ++ (← to_bytes proof.length 4 .big))
  else some frame.data

def signed_frame (frame : Frame) : Option Frame := do
  some { frame with data := ← signed_data frame }

def signed_content (tx : FrameTx) : Option FrameTx := do
  some { tx with frames := ← tx.frames.mapM signed_frame }

/-- Frames for which `frame_root` does not raise. -/
structure Frame.WellFormed (frame : Frame) : Prop where
  mode : 0 ≤ frame.mode ∧ frame.mode < 2 ^ 8
  flags : 0 ≤ frame.flags ∧ frame.flags < 2 ^ 8
  target : frame.target.length = 20
  execution : 0 ≤ frame.limits.execution ∧ frame.limits.execution < 2 ^ 64
  state : 0 ≤ frame.limits.state ∧ frame.limits.state < 2 ^ 64
  value : 0 ≤ frame.value ∧ frame.value < 2 ^ 256
  /-- `data` is `k`, `m`, a key of `k` bytes, not all zero, a message of `m` bytes, and a proof. -/
  claim : frame.mode = PROOF →
    ∃ k m rest, frame.data = k :: m :: rest ∧
      32 ≤ k.toNat ∧ k.toNat ≤ 64 ∧ 32 ≤ m.toNat ∧ m.toNat ≤ 64 ∧
      k.toNat + m.toNat ≤ rest.length ∧
      (∃ x ∈ rest.take k.toNat, x ≠ 0) ∧
      rest.length - (k.toNat + m.toNat) < 2 ^ 32
  data : frame.mode ≠ PROOF → frame.data.length < 2 ^ 256

/-- Transactions for which `compute_sig_hash_40` does not raise. -/
structure FrameTx.WellFormed (tx : FrameTx) : Prop where
  chain_id : 0 ≤ tx.chain_id ∧ tx.chain_id < 2 ^ 256
  nonce_keys_length : tx.nonce_keys.length < 2 ^ 256
  nonce_keys : ∀ key ∈ tx.nonce_keys, 0 ≤ key ∧ key < 2 ^ 256
  nonce : 0 ≤ tx.nonce ∧ tx.nonce < 2 ^ 64
  sender : tx.sender.length = 20
  frames_length : tx.frames.length < 2 ^ 256
  frames : ∀ frame ∈ tx.frames, frame.WellFormed
  max_fee : 0 ≤ tx.fees.max_fee ∧ tx.fees.max_fee < 2 ^ 128
  max_priority_fee_per_gas :
    0 ≤ tx.fees.max_priority_fee_per_gas ∧ tx.fees.max_priority_fee_per_gas < 2 ^ 128
  blob_versioned_hashes_length : tx.blob_versioned_hashes.length < 2 ^ 256
  blob_versioned_hashes : ∀ h ∈ tx.blob_versioned_hashes, h.length = 32

end SigHash
