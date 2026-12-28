import SigHash.Proof.Merkle

/-!
# Roots of lists, byte lists, containers and unions

Three things are proved for each:
- when it has a result;
- that the result has `BYTES_PER_CHUNK` bytes;
- that the same root means the same content, unless a collision is found.
-/

namespace SigHash

variable {H : Bytes → Bytes}

/-! ## Integers that fit -/

theorem uint_root_isSome_iff {value : Int} {size : Nat} :
    (∃ r, uint_root value size = some r) ↔ 0 ≤ value ∧ value < 256 ^ size := by
  simp only [uint_root, to_bytes]
  split <;> simp_all

theorem uint8_root_isSome_iff {value : Int} :
    (∃ r, uint_root value 1 = some r) ↔ 0 ≤ value ∧ value < 2 ^ 8 := by
  simp only [uint_root_isSome_iff, Int.reducePow]

theorem uint64_root_isSome_iff {value : Int} :
    (∃ r, uint_root value 8 = some r) ↔ 0 ≤ value ∧ value < 2 ^ 64 := by
  simp only [uint_root_isSome_iff, Int.reducePow]

theorem uint128_root_isSome_iff {value : Int} :
    (∃ r, uint_root value 16 = some r) ↔ 0 ≤ value ∧ value < 2 ^ 128 := by
  simp only [uint_root_isSome_iff, Int.reducePow]

theorem uint256_root_isSome_iff {value : Int} :
    (∃ r, uint_root value 32 = some r) ↔ 0 ≤ value ∧ value < 2 ^ 256 := by
  simp only [uint_root_isSome_iff, Int.reducePow]

/-! ## `chunked` -/

theorem chunked_forall_length (data : Bytes) (size : Nat) :
    ∀ c ∈ chunked data size, c.length ≤ size := by
  fun_induction chunked data size <;> grind

theorem chunked_length_eq {data data' : Bytes} (size : Nat) (hl : data.length = data'.length) :
    (chunked data size).length = (chunked data' size).length := by
  fun_induction chunked data size generalizing data' <;> grind [chunked]

/-- Two byte strings of the same length are equal if their padded chunks are. -/
theorem chunked_inj {size : Nat} {data data' : Bytes}
    (hs : 0 < size) (hl : data.length = data'.length)
    (h : (chunked data size).map pad = (chunked data' size).map pad) :
    data = data' := by
  fun_induction chunked data size generalizing data' with
  | case1 => grind [chunked, pad_inj, List.take_append_drop]
  | case2 => simp_all

/-! ## `hash_nodes(merkleize_progressive(chunks), uint_root(value, size))` -/

/-- The common form of the roots of progressive lists, byte lists and containers. -/
def mix_in (H : Bytes → Bytes) (chunks : List Bytes) (value size : Nat) : Option Bytes := do
  hash_nodes H (← merkleize_progressive H chunks) (← uint_root value size)

theorem mix_in_eq_some {chunks : List Bytes} {value size : Nat} {r : Bytes} :
    mix_in H chunks value size = some r ↔
      ∃ a, merkleize_progressive H chunks = some a ∧
      ∃ b, uint_root value size = some b ∧
        hash_nodes H a b = some r := by
  simp only [mix_in, bind, Option.bind_eq_some_iff]

theorem mix_in_length (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {chunks : List Bytes} {value size : Nat} {r : Bytes}
    (h : mix_in H chunks value size = some r) :
    r.length = BYTES_PER_CHUNK := by
  grind [mix_in_eq_some, hash_nodes_length]

theorem mix_in_inj {chunks chunks' : List Bytes} {value value' size : Nat} {r : Bytes}
    (h : mix_in H chunks value size = some r) (h' : mix_in H chunks' value' size = some r)
    (hc : mix_in_collision H chunks chunks' (uint_root value size) (uint_root value' size) = none) :
    value = value' ∧ (chunks.length = chunks'.length → chunks = chunks') := by
  obtain ⟨a, ha, b, hb, hr⟩ := mix_in_eq_some.1 h
  obtain ⟨a', ha', b', hb', hr'⟩ := mix_in_eq_some.1 h'
  simp only [mix_in_collision, orElse_eq_none, ha, ha', hb, hb', both_some] at hc
  obtain ⟨rfl, rfl⟩ := hash_nodes_inj hr hr' hc.1
  exact ⟨Int.natCast_inj.1 (uint_root_inj hb hb'),
    fun hl => merkleize_progressive_inj _ (Nat.le_refl _) hl ha ha' hc.2⟩

theorem mix_in_isSome_iff (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {chunks : List Bytes} {value size : Nat}
    (hs : size ≤ BYTES_PER_CHUNK) (h : ∀ x ∈ chunks, x.length = BYTES_PER_CHUNK) :
    (∃ r, mix_in H chunks value size = some r) ↔ value < 256 ^ size := by
  obtain ⟨a, ha, hal⟩ := merkleize_progressive_isSome hH 0 h
  have hsome := uint_root_isSome_iff (value := value) (size := size)
  cases hb : uint_root value size with
  | none => simp_all [mix_in, ← Int.ofNat_lt]
  | some b => simp_all [mix_in, hash_nodes, uint_root_length hb hs, ← Int.ofNat_lt]

/-! ## `progressive_list_root` -/

theorem progressive_list_root_length (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {roots : List Bytes} {r : Bytes}
    (h : progressive_list_root H roots = some r) :
    r.length = BYTES_PER_CHUNK :=
  mix_in_length hH h

theorem progressive_list_root_inj {roots roots' : List Bytes} {r : Bytes}
    (h : progressive_list_root H roots = some r) (h' : progressive_list_root H roots' = some r)
    (hc : progressive_list_root_collision H roots roots' = none) :
    roots = roots' :=
  let ⟨hl, heq⟩ := mix_in_inj h h' hc
  heq hl

theorem progressive_list_root_isSome_iff (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {roots : List Bytes}
    (h : ∀ x ∈ roots, x.length = BYTES_PER_CHUNK) :
    (∃ r, progressive_list_root H roots = some r) ↔ roots.length < 2 ^ 256 :=
  mix_in_isSome_iff hH (by decide) h

/-! ## `progressive_byte_list_root` -/

theorem progressive_byte_list_root_length (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {data : Bytes} {r : Bytes}
    (h : progressive_byte_list_root H data = some r) :
    r.length = BYTES_PER_CHUNK :=
  mix_in_length hH h

theorem progressive_byte_list_root_inj {data data' : Bytes} {r : Bytes}
    (h : progressive_byte_list_root H data = some r)
    (h' : progressive_byte_list_root H data' = some r)
    (hc : progressive_byte_list_root_collision H data data' = none) :
    data = data' :=
  let ⟨hl, heq⟩ := mix_in_inj h h' hc
  chunked_inj (by decide) hl (heq (by simp [chunked_length_eq _ hl]))

theorem progressive_byte_list_root_isSome_iff (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {data : Bytes} :
    (∃ r, progressive_byte_list_root H data = some r) ↔ data.length < 2 ^ 256 :=
  mix_in_isSome_iff hH (by decide) (by grind [chunked_forall_length, pad_length])

/-! ## `progressive_container_root` -/

theorem progressive_container_root_eq (field_roots : List Bytes) :
    progressive_container_root H field_roots =
      mix_in H field_roots ((1 <<< field_roots.length) - 1) BYTES_PER_CHUNK := by
  simp only [progressive_container_root, mix_in, bind, Option.bind_comm (uint_root _ _)]

theorem progressive_container_root_length (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {field_roots : List Bytes} {r : Bytes}
    (h : progressive_container_root H field_roots = some r) :
    r.length = BYTES_PER_CHUNK := by
  grind [progressive_container_root_eq, mix_in_length]

theorem progressive_container_root_inj {field_roots field_roots' : List Bytes} {r : Bytes}
    (hl : field_roots.length = field_roots'.length)
    (h : progressive_container_root H field_roots = some r)
    (h' : progressive_container_root H field_roots' = some r)
    (hc : progressive_container_root_collision H field_roots field_roots' = none) :
    field_roots = field_roots' := by
  rw [progressive_container_root_eq] at h h'
  exact (mix_in_inj h h' hc).2 hl

/-- `progressive_container_root` has a result for up to as many fields as a chunk has bits. -/
theorem progressive_container_root_isSome (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {field_roots : List Bytes}
    (hl : field_roots.length ≤ 8 * BYTES_PER_CHUNK)
    (h : ∀ x ∈ field_roots, x.length = BYTES_PER_CHUNK) :
    ∃ r, progressive_container_root H field_roots = some r := by
  rw [progressive_container_root_eq, mix_in_isSome_iff hH (by decide) h, Nat.one_shiftLeft]
  lia [Nat.pow_le_pow_right Nat.two_pos hl]

/-! ## `compatible_union_root` -/

theorem compatible_union_root_eq_some {root : Bytes} {selector : Int} {r : Bytes} :
    compatible_union_root H root selector = some r ↔
      ∃ b, uint_root selector 1 = some b ∧ hash_nodes H root b = some r := by
  simp only [compatible_union_root, bind, Option.bind_eq_some_iff]

theorem compatible_union_root_length (hH : ∀ x, (H x).length = BYTES_PER_CHUNK)
    {root : Bytes} {selector : Int} {r : Bytes}
    (h : compatible_union_root H root selector = some r) :
    r.length = BYTES_PER_CHUNK := by
  grind [compatible_union_root_eq_some, hash_nodes_length]

theorem compatible_union_root_inj {root root' : Bytes} {selector selector' : Int} {r : Bytes}
    (h : compatible_union_root H root selector = some r)
    (h' : compatible_union_root H root' selector' = some r)
    (hc : compatible_union_root_collision H root selector root' selector' = none) :
    root = root' := by
  obtain ⟨b, hb, hr⟩ := compatible_union_root_eq_some.1 h
  obtain ⟨b', hb', hr'⟩ := compatible_union_root_eq_some.1 h'
  simp only [compatible_union_root_collision, hb, hb', both_some] at hc
  exact (hash_nodes_inj hr hr' hc).1

/-! ## `compatible_union_root(progressive_container_root(field_roots), 0x01)` -/

theorem container_inj {field_roots field_roots' : List Bytes} {root root' r : Bytes}
    (hl : field_roots.length = field_roots'.length)
    (h : progressive_container_root H field_roots = some root)
    (h' : progressive_container_root H field_roots' = some root')
    (hr : compatible_union_root H root 0x01 = some r)
    (hr' : compatible_union_root H root' 0x01 = some r)
    (hc : container_collision H (some field_roots) (some field_roots') = none) :
    field_roots = field_roots' := by
  simp only [container_collision, both_some, orElse_eq_none, h, h'] at hc
  obtain rfl := compatible_union_root_inj hr hr' hc.1
  exact progressive_container_root_inj hl h h' hc.2

theorem container_isSome (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) {field_roots : List Bytes}
    (hl : field_roots.length ≤ 8 * BYTES_PER_CHUNK)
    (h : ∀ x ∈ field_roots, x.length = BYTES_PER_CHUNK) :
    ∃ root r, progressive_container_root H field_roots = some root ∧
      compatible_union_root H root 0x01 = some r := by
  obtain ⟨root, hroot⟩ := progressive_container_root_isSome hH hl h
  obtain ⟨b, hb⟩ := (uint8_root_isSome_iff (value := 1)).2 (by decide)
  simp [BYTES_PER_CHUNK, hroot, compatible_union_root, hb, hash_nodes, uint_root_length hb,
    progressive_container_root_length hH hroot]

end SigHash
