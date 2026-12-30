/-!
# Model of `frame_tx_hashes.py`

One definition per Python function up to `compute_sig_hash_40`, with the same name and order.
A Python raise is `none`.
-/

namespace SigHash

abbrev Bytes := List UInt8

/-! ## Python built-ins -/

/-- The `length` lowest base-256 digits of `n`, lowest first. -/
def digits (n : Nat) : (length : Nat) → Bytes
  | 0 => []
  | length + 1 => UInt8.ofNat (n % 256) :: digits (n / 256) length

inductive ByteOrder
  | little
  | big

/-- `value.to_bytes(length, byteorder)`; `OverflowError` is `none`. -/
def to_bytes (value : Int) (length : Nat) (byteorder : ByteOrder) : Option Bytes :=
  if 0 ≤ value ∧ value < 256 ^ length then
    match byteorder with
    | .little => some (digits value.toNat length)
    | .big => some (digits value.toNat length).reverse
  else none

/-- `[data[i:i + size] for i in range(0, len(data), size)]`, for `size > 0`. -/
def chunked (data : Bytes) (size : Nat) : List Bytes :=
  if 0 < size ∧ 0 < data.length then
    data.take size :: chunked (data.drop size) size
  else []
termination_by data.length

/-! ## `frame_tx_hashes.py` -/

abbrev BYTES_PER_CHUNK : Nat := 40
abbrev PROOF : Int := 3

def DOMAIN_FRAME_TX : Bytes := [0x06, 0x00, 0x00, 0x08]
def SHAKE256_320_SSZ_SIGNING_PREFIX : Bytes := [0x81]

structure FrameGasAmounts where
  execution : Int
  state : Int

structure Frame where
  mode : Int
  flags : Int
  target : Bytes
  limits : FrameGasAmounts
  value : Int
  data : Bytes

structure FrameTxFees where
  max_fee : Int
  max_priority_fee_per_gas : Int

structure FrameTx where
  chain_id : Int
  nonce_keys : List Int
  nonce : Int
  sender : Bytes
  frames : List Frame
  fees : FrameTxFees
  blob_versioned_hashes : List Bytes

def pad (data : Bytes) : Bytes :=
  data.rightpad BYTES_PER_CHUNK 0

section
-- `H x` stands for `shake_256(x).digest(BYTES_PER_CHUNK)`.
variable (H : Bytes → Bytes)

def hash_nodes (a b : Bytes) : Option Bytes :=
  if a.length = b.length ∧ b.length = BYTES_PER_CHUNK then
    some (H (a ++ b))
  else none

/-- `[hash_nodes(nodes[i], nodes[i + 1]) for i in range(0, len(nodes), 2)]` -/
def hash_pairs : List Bytes → Option (List Bytes)
  | [] => some []
  | [_] => none
  | a :: b :: nodes => do
    let node ← hash_nodes H a b
    let nodes ← hash_pairs nodes
    some (node :: nodes)

/-- The loop in `merkleize` terminates because `hash_pairs` halves the number of nodes. -/
theorem hash_pairs_length {H : Bytes → Bytes} {nodes nodes' : List Bytes}
    (h : hash_pairs H nodes = some nodes') :
    nodes.length = 2 * nodes'.length := by
  fun_induction hash_pairs H nodes generalizing nodes' <;> grind [Option.bind_eq_some_iff]

def merkleize (chunks : List Bytes) (limit : Nat) : Option Bytes :=
  loop (chunks ++ List.replicate (limit - chunks.length) (pad []))
where
  /-- `while len(nodes) > 1: nodes = [...]`, then `return nodes[0]`. -/
  loop (nodes : List Bytes) : Option Bytes :=
    if nodes.length > 1 then
      match _ : hash_pairs H nodes with
      | some nodes' => loop nodes'
      | none => none
    else nodes[0]?
  termination_by nodes.length
  decreasing_by lia [hash_pairs_length]

def merkleize_progressive (chunks : List Bytes) (num_leaves : Nat := 1) : Option Bytes :=
  if chunks.length = 0 then
    some (pad [])
  else
    match _ : merkleize H (chunks.take num_leaves) num_leaves with
    | none => none
    | some a => do
      hash_nodes H a (← merkleize_progressive (chunks.drop num_leaves) (num_leaves * 4))
termination_by chunks.length
decreasing_by grind [merkleize, merkleize.loop]

def uint_root (value : Int) (size : Nat) : Option Bytes := do
  some (pad (← to_bytes value size .little))

def byte_vector_root (data : Bytes) (size : Nat) : Option Bytes :=
  if data.length = size ∧ size ≤ BYTES_PER_CHUNK then some (pad data) else none

def progressive_list_root (roots : List Bytes) : Option Bytes := do
  hash_nodes H (← merkleize_progressive H roots) (← uint_root roots.length 32)

def progressive_byte_list_root (data : Bytes) : Option Bytes := do
  let chunks := (chunked data BYTES_PER_CHUNK).map pad
  hash_nodes H (← merkleize_progressive H chunks) (← uint_root data.length 32)

def progressive_container_root (field_roots : List Bytes) : Option Bytes := do
  let active_fields ← uint_root ((1 <<< field_roots.length) - 1 : Nat) BYTES_PER_CHUNK
  hash_nodes H (← merkleize_progressive H field_roots) active_fields

def compatible_union_root (root : Bytes) (selector : Int) : Option Bytes := do
  hash_nodes H root (← uint_root selector 1)

def claim_length (data : Bytes) : Option Nat :=
  match data with
  | k :: m :: _ =>
    let k := k.toNat
    let m := m.toNat
    if 32 ≤ k ∧ k ≤ 64 ∧ 32 ≤ m ∧ m ≤ 64 ∧
        data.length ≥ 2 + k + m ∧ ((data.take (2 + k)).drop 2).any (· ≠ 0) then
      some (2 + k + m)
    else none
  | _ => none

def frame_root (frame : Frame) : Option Bytes := do
  let data ←
    if frame.mode = PROOF then do
      let «end» ← claim_length frame.data
      let proof := frame.data.drop «end»
      some (frame.data.take «end» ++ (← to_bytes proof.length 4 .big))
    else some frame.data
  compatible_union_root H (← progressive_container_root H [
    ← uint_root frame.mode 1,
    ← uint_root frame.flags 1,
    ← byte_vector_root frame.target 20,
    ← progressive_container_root H
      [← uint_root frame.limits.execution 8, ← uint_root frame.limits.state 8],
    ← uint_root frame.value 32,
    ← progressive_byte_list_root H data,
  ]) 0x01

def payload_root (tx : FrameTx) : Option Bytes := do
  compatible_union_root H (← progressive_container_root H [
    ← uint_root tx.chain_id 32,
    ← progressive_list_root H (← tx.nonce_keys.mapM fun key => uint_root key 32),
    ← uint_root tx.nonce 8,
    ← byte_vector_root tx.sender 20,
    ← progressive_list_root H (← tx.frames.mapM fun frame => frame_root H frame),
    ← progressive_container_root H [
      ← uint_root tx.fees.max_fee 16,
      ← uint_root tx.fees.max_priority_fee_per_gas 16,
    ],
    ← progressive_list_root H (← tx.blob_versioned_hashes.mapM fun h => byte_vector_root h 32),
  ]) 0x01

def signing_preimage (tx : FrameTx) : Option Bytes := do
  let domain := DOMAIN_FRAME_TX ++ List.replicate (BYTES_PER_CHUNK - 4) 0
  some (SHAKE256_320_SSZ_SIGNING_PREFIX ++ (← payload_root H tx) ++ domain)

def compute_sig_hash_40 (tx : FrameTx) : Option Bytes := do
  some (H (← signing_preimage H tx))

end

end SigHash
