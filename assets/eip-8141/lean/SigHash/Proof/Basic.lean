import SigHash.Collision

/-!
# `pad`, `hash_nodes`, `to_bytes`, `uint_root` and `byte_vector_root`
-/

namespace SigHash

variable {H : Bytes → Bytes}

/-! ## Options -/

theorem orElse_eq_none {α : Type} {x y : Option α} : (x <|> y) = none ↔ x = none ∧ y = none := by
  simp

theorem both_some {α β : Type} (a b : α) (f : α → α → Option β) :
    both (some a) (some b) f = f a b := by
  rw [both]

/-! ## Padding to a chunk -/

theorem pad_length {a : Bytes} (h : a.length ≤ BYTES_PER_CHUNK) :
    (pad a).length = BYTES_PER_CHUNK := by
  grind [pad]

theorem pad_inj {a b : Bytes} (hp : pad a = pad b) (h : a.length = b.length) : a = b :=
  List.append_inj_left hp h

/-! ## `hash_collision` and `hash_nodes` -/

theorem eq_of_hash_collision_eq_none {a b : Bytes}
    (h : hash_collision H a b = none) (heq : H a = H b) :
    a = b := by
  grind [hash_collision]

theorem hash_nodes_eq_some {a b r : Bytes} :
    hash_nodes H a b = some r ↔
      a.length = BYTES_PER_CHUNK ∧ b.length = BYTES_PER_CHUNK ∧ H (a ++ b) = r := by
  grind [hash_nodes]

theorem hash_nodes_length (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) {a b r : Bytes}
    (h : hash_nodes H a b = some r) :
    r.length = BYTES_PER_CHUNK := by
  grind [hash_nodes_eq_some]

theorem hash_nodes_inj {a b a' b' r : Bytes}
    (h : hash_nodes H a b = some r) (h' : hash_nodes H a' b' = some r)
    (hc : hash_nodes_collision H a b a' b' = none) :
    a = a' ∧ b = b' := by
  obtain ⟨ha, _, hr⟩ := hash_nodes_eq_some.1 h
  obtain ⟨ha', _, hr'⟩ := hash_nodes_eq_some.1 h'
  have : a ++ b = a' ++ b' := eq_of_hash_collision_eq_none hc (hr.trans hr'.symm)
  exact List.append_inj this (ha.trans ha'.symm)

/-! ## `to_bytes`, `uint_root` and `byte_vector_root` -/

theorem digits_length (n length : Nat) : (digits n length).length = length := by
  fun_induction digits n length <;> grind

theorem digits_inj {n m length : Nat}
    (h : digits n length = digits m length) (hn : n < 256 ^ length) (hm : m < 256 ^ length) :
    n = m := by
  fun_induction digits n length generalizing m <;> grind [digits]

theorem to_bytes_eq_some {value : Int} {length : Nat} {byteorder : ByteOrder} {r : Bytes} :
    to_bytes value length byteorder = some r ↔
      0 ≤ value ∧ value < 256 ^ length ∧
      (match byteorder with
        | .little => digits value.toNat length
        | .big => (digits value.toNat length).reverse) = r := by
  grind [to_bytes]

theorem to_bytes_length {value : Int} {length : Nat} {byteorder : ByteOrder} {r : Bytes}
    (h : to_bytes value length byteorder = some r) :
    r.length = length := by
  grind [to_bytes_eq_some, digits_length]

theorem to_bytes_inj {value value' : Int} {length : Nat} {byteorder : ByteOrder} {r : Bytes}
    (h : to_bytes value length byteorder = some r)
    (h' : to_bytes value' length byteorder = some r) :
    value = value' := by
  grind [to_bytes_eq_some, digits_inj, List.reverse_inj]

theorem uint_root_length {value : Int} {size : Nat} {r : Bytes}
    (h : uint_root value size = some r) (hs : size ≤ BYTES_PER_CHUNK) :
    r.length = BYTES_PER_CHUNK := by
  grind [uint_root, Option.bind_eq_some_iff, to_bytes_length, pad_length]

theorem uint_root_inj {value value' : Int} {size : Nat} {r : Bytes}
    (h : uint_root value size = some r) (h' : uint_root value' size = some r) :
    value = value' := by
  grind [uint_root, Option.bind_eq_some_iff, to_bytes_length, pad_inj, to_bytes_inj]

theorem byte_vector_root_isSome_iff {data : Bytes} {size : Nat} (hs : size ≤ BYTES_PER_CHUNK) :
    (∃ r, byte_vector_root data size = some r) ↔ data.length = size := by
  simp [byte_vector_root, hs]

theorem byte_vector_root_length {data : Bytes} {size : Nat} {r : Bytes}
    (h : byte_vector_root data size = some r) :
    r.length = BYTES_PER_CHUNK := by
  grind [byte_vector_root, pad_length]

theorem byte_vector_root_inj {data data' : Bytes} {size : Nat} {r : Bytes}
    (h : byte_vector_root data size = some r) (h' : byte_vector_root data' size = some r) :
    data = data' := by
  grind [byte_vector_root, pad_inj]

end SigHash
