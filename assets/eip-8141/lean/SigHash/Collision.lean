import SigHash.Spec

/-!
# Finding a collision

`collision` compares the computations of two signature hashes, one call of `H` at a time.
It returns the first pair of different inputs with the same output that it finds.
`hash_collision` tests every pair before it is returned.
-/

namespace SigHash

/-- Two different inputs of `H` with the same output. -/
structure Collision (H : Bytes → Bytes) where
  a : Bytes
  b : Bytes
  ne : a ≠ b
  eq : H a = H b

section
variable (H : Bytes → Bytes)

def hash_collision (a b : Bytes) : Option (Collision H) :=
  if h : a ≠ b ∧ H a = H b then some ⟨a, b, h.1, h.2⟩ else none

/-- `f` applied to both values, or `none` if one of them is missing. -/
def both {α β : Type} (x y : Option α) (f : α → α → Option β) : Option β :=
  match x, y with
  | some a, some b => f a b
  | _, _ => none

/-- The first result of `f` on two elements at the same position. -/
def first {α β : Type} (f : α → α → Option β) : List α → List α → Option β
  | x :: xs, y :: ys => f x y <|> first f xs ys
  | _, _ => none

def hash_nodes_collision (a b a' b' : Bytes) : Option (Collision H) :=
  hash_collision H (a ++ b) (a' ++ b')

def hash_pairs_collision : List Bytes → List Bytes → Option (Collision H)
  | a :: b :: nodes, a' :: b' :: nodes' =>
    hash_nodes_collision H a b a' b' <|> hash_pairs_collision nodes nodes'
  | _, _ => none

/-- Compares the `while` loops of two `merkleize` calls, for at most `levels` rounds. -/
def merkleize_loop_collision : (levels : Nat) → List Bytes → List Bytes → Option (Collision H)
  | 0, _, _ => none
  | levels + 1, nodes, nodes' =>
    hash_pairs_collision H nodes nodes' <|>
    both (hash_pairs H nodes) (hash_pairs H nodes') (merkleize_loop_collision levels)

def merkleize_collision (chunks chunks' : List Bytes) (limit : Nat) : Option (Collision H) :=
  let nodes := chunks ++ List.replicate (limit - chunks.length) (pad [])
  let nodes' := chunks' ++ List.replicate (limit - chunks'.length) (pad [])
  merkleize_loop_collision H nodes.length nodes nodes'

/-- Compares two `merkleize_progressive` calls, for at most `subtrees` subtrees. -/
def merkleize_progressive_collision :
    (subtrees : Nat) → List Bytes → List Bytes → (num_leaves : Nat) → Option (Collision H)
  | subtrees + 1, chunks@(_ :: _), chunks'@(_ :: _), num_leaves =>
    both
      (merkleize H (chunks.take num_leaves) num_leaves)
      (merkleize H (chunks'.take num_leaves) num_leaves)
      (fun a a' =>
        both
          (merkleize_progressive H (chunks.drop num_leaves) (num_leaves * 4))
          (merkleize_progressive H (chunks'.drop num_leaves) (num_leaves * 4))
          (fun b b' => hash_nodes_collision H a b a' b')) <|>
    merkleize_collision H (chunks.take num_leaves) (chunks'.take num_leaves) num_leaves <|>
    merkleize_progressive_collision subtrees (chunks.drop num_leaves) (chunks'.drop num_leaves)
      (num_leaves * 4)
  | _, _, _, _ => none

/-- Compares two calls of `hash_nodes(merkleize_progressive(chunks), b)`. -/
def mix_in_collision (chunks chunks' : List Bytes) (b b' : Option Bytes) : Option (Collision H) :=
  both (merkleize_progressive H chunks) (merkleize_progressive H chunks')
    (fun a a' => both b b' (fun b b' => hash_nodes_collision H a b a' b')) <|>
  merkleize_progressive_collision H chunks.length chunks chunks' 1

def progressive_list_root_collision (roots roots' : List Bytes) : Option (Collision H) :=
  mix_in_collision H roots roots' (uint_root roots.length 32) (uint_root roots'.length 32)

def progressive_byte_list_root_collision (data data' : Bytes) : Option (Collision H) :=
  mix_in_collision H ((chunked data BYTES_PER_CHUNK).map pad)
    ((chunked data' BYTES_PER_CHUNK).map pad)
    (uint_root data.length 32) (uint_root data'.length 32)

def progressive_container_root_collision (field_roots field_roots' : List Bytes) :
    Option (Collision H) :=
  mix_in_collision H field_roots field_roots'
    (uint_root ((1 <<< field_roots.length) - 1 : Nat) BYTES_PER_CHUNK)
    (uint_root ((1 <<< field_roots'.length) - 1 : Nat) BYTES_PER_CHUNK)

def compatible_union_root_collision (root : Bytes) (selector : Int) (root' : Bytes)
    (selector' : Int) : Option (Collision H) :=
  both (uint_root selector 1) (uint_root selector' 1)
    (fun b b' => hash_nodes_collision H root b root' b')

/-- Compares two `compatible_union_root(progressive_container_root(field_roots), 0x01)` calls. -/
def container_collision (field_roots field_roots' : Option (List Bytes)) : Option (Collision H) :=
  both field_roots field_roots' (fun field_roots field_roots' =>
    both (progressive_container_root H field_roots) (progressive_container_root H field_roots')
      (fun root root' => compatible_union_root_collision H root 0x01 root' 0x01) <|>
    progressive_container_root_collision H field_roots field_roots')

def limits_field_roots (limits : FrameGasAmounts) : Option (List Bytes) := do
  some [← uint_root limits.execution 8, ← uint_root limits.state 8]

/-- The field roots that `frame_root` combines. -/
def frame_field_roots (frame : Frame) : Option (List Bytes) := do
  let data ← signed_data frame
  some [
    ← uint_root frame.mode 1,
    ← uint_root frame.flags 1,
    ← byte_vector_root frame.target 20,
    ← progressive_container_root H (← limits_field_roots frame.limits),
    ← uint_root frame.value 32,
    ← progressive_byte_list_root H data,
  ]

def frame_root_collision (frame frame' : Frame) : Option (Collision H) :=
  container_collision H (frame_field_roots H frame) (frame_field_roots H frame') <|>
  both (limits_field_roots frame.limits) (limits_field_roots frame'.limits)
    (progressive_container_root_collision H) <|>
  both (signed_data frame) (signed_data frame') (progressive_byte_list_root_collision H)

def fees_field_roots (fees : FrameTxFees) : Option (List Bytes) := do
  some [← uint_root fees.max_fee 16, ← uint_root fees.max_priority_fee_per_gas 16]

def nonce_key_roots (tx : FrameTx) : Option (List Bytes) :=
  tx.nonce_keys.mapM fun key => uint_root key 32

def frame_roots (tx : FrameTx) : Option (List Bytes) :=
  tx.frames.mapM fun frame => frame_root H frame

def blob_versioned_hash_roots (tx : FrameTx) : Option (List Bytes) :=
  tx.blob_versioned_hashes.mapM fun h => byte_vector_root h 32

/-- The field roots that `payload_root` combines. -/
def payload_field_roots (tx : FrameTx) : Option (List Bytes) := do
  some [
    ← uint_root tx.chain_id 32,
    ← progressive_list_root H (← nonce_key_roots tx),
    ← uint_root tx.nonce 8,
    ← byte_vector_root tx.sender 20,
    ← progressive_list_root H (← frame_roots H tx),
    ← progressive_container_root H (← fees_field_roots tx.fees),
    ← progressive_list_root H (← blob_versioned_hash_roots tx),
  ]

def payload_root_collision (tx tx' : FrameTx) : Option (Collision H) :=
  container_collision H (payload_field_roots H tx) (payload_field_roots H tx') <|>
  both (nonce_key_roots tx) (nonce_key_roots tx') (progressive_list_root_collision H) <|>
  both (frame_roots H tx) (frame_roots H tx') (progressive_list_root_collision H) <|>
  first (frame_root_collision H) tx.frames tx'.frames <|>
  both (fees_field_roots tx.fees) (fees_field_roots tx'.fees)
    (progressive_container_root_collision H) <|>
  both (blob_versioned_hash_roots tx) (blob_versioned_hash_roots tx')
    (progressive_list_root_collision H)

def signing_preimage_collision (tx tx' : FrameTx) : Option (Collision H) :=
  both (signing_preimage H tx) (signing_preimage H tx') (hash_collision H)

/-- Compares two `compute_sig_hash_40` calls. -/
def collision (tx₁ tx₂ : FrameTx) : Option (Collision H) :=
  signing_preimage_collision H tx₁ tx₂ <|> payload_root_collision H tx₁ tx₂

end

end SigHash
