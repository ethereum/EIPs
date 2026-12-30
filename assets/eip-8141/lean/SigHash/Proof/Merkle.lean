import SigHash.Proof.Basic

/-!
# `hash_pairs`, `merkleize` and `merkleize_progressive`

Two things are proved for each:
- when it has a result;
- that two lists of the same length with the same result are equal, unless a collision is found.
-/

namespace SigHash

variable {H : Bytes → Bytes}

/-! ## `hash_pairs` -/

theorem hash_pairs_inj {nodes nodes' next : List Bytes}
    (hl : nodes.length = nodes'.length)
    (h : hash_pairs H nodes = some next) (h' : hash_pairs H nodes' = some next)
    (hc : hash_pairs_collision H nodes nodes' = none) :
    nodes = nodes' := by
  match nodes, nodes' with
  | [], [] => rfl
  | a :: b :: nodes, a' :: b' :: nodes' =>
    simp only [hash_pairs, bind, Option.bind_eq_some_iff, Option.some.injEq] at h h'
    obtain ⟨node, hn, rest, hr, rfl⟩ := h
    obtain ⟨_, hn', _, hr', ⟨⟩⟩ := h'
    grind [hash_pairs_collision, hash_nodes_inj hn hn', hash_pairs_inj _ hr hr']

theorem hash_pairs_isSome (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) {nodes : List Bytes}
    (hl : nodes.length % 2 = 0) (h : ∀ x ∈ nodes, x.length = BYTES_PER_CHUNK) :
    ∃ next, hash_pairs H nodes = some next ∧ ∀ x ∈ next, x.length = BYTES_PER_CHUNK := by
  fun_induction hash_pairs H nodes <;> grind [hash_nodes]

/-! ## `merkleize` -/

theorem merkleize_loop_eq_some {nodes : List Bytes} {r : Bytes} (h1 : nodes.length > 1) :
    merkleize.loop H nodes = some r ↔
      ∃ next, hash_pairs H nodes = some next ∧ merkleize.loop H next = some r := by
  grind [merkleize.loop]

theorem merkleize_loop_inj (levels : Nat) {nodes nodes' : List Bytes} {r : Bytes}
    (hle : nodes.length ≤ 2 ^ levels) (hl : nodes.length = nodes'.length)
    (h : merkleize.loop H nodes = some r) (h' : merkleize.loop H nodes' = some r)
    (hc : merkleize_loop_collision H levels nodes nodes' = none) :
    nodes = nodes' := by
  match nodes, nodes', levels with
  | [], [], _ | [_], [_], _ => grind [merkleize.loop]
  | a :: b :: nodes, a' :: b' :: nodes', levels + 1 =>
    obtain ⟨next, hn, h⟩ := (merkleize_loop_eq_some (by simp)).1 h
    obtain ⟨next', hn', h'⟩ := (merkleize_loop_eq_some (by simp)).1 h'
    simp only [merkleize_loop_collision, orElse_eq_none, hn, hn', both_some] at hc
    obtain rfl := merkleize_loop_inj levels (by lia [hash_pairs_length hn])
      (by lia [hash_pairs_length hn, hash_pairs_length hn']) h h' hc.2
    exact hash_pairs_inj hl hn hn' hc.1

theorem merkleize_inj {chunks chunks' : List Bytes} {limit : Nat} {r : Bytes}
    (hl : chunks.length = chunks'.length)
    (h : merkleize H chunks limit = some r) (h' : merkleize H chunks' limit = some r)
    (hc : merkleize_collision H chunks chunks' limit = none) :
    chunks = chunks' := by
  have := merkleize_loop_inj _ (Nat.le_of_lt Nat.lt_two_pow_self) (by simp [hl]) h h' hc
  simpa [hl] using this

theorem merkleize_loop_isSome (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) (k : Nat)
    {nodes : List Bytes}
    (hl : nodes.length = 2 ^ k) (h : ∀ x ∈ nodes, x.length = BYTES_PER_CHUNK) :
    ∃ r, merkleize.loop H nodes = some r ∧ r.length = BYTES_PER_CHUNK := by
  match k with
  | 0 => exact ⟨nodes[0], by grind [merkleize.loop], by grind⟩
  | k + 1 =>
    obtain ⟨next, hn, hnext⟩ := hash_pairs_isSome hH (by lia) h
    grind [merkleize.loop, merkleize_loop_isSome hH k (by lia [hash_pairs_length hn]) hnext]

theorem merkleize_isSome (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) {chunks : List Bytes} {k : Nat}
    (hl : chunks.length ≤ 2 ^ k) (h : ∀ x ∈ chunks, x.length = BYTES_PER_CHUNK) :
    ∃ r, merkleize H chunks (2 ^ k) = some r ∧ r.length = BYTES_PER_CHUNK :=
  merkleize_loop_isSome hH k (by simp [hl]) (by grind [pad_length])

/-! ## `merkleize_progressive` -/

theorem merkleize_progressive_eq_some {chunks : List Bytes} {n : Nat} {r : Bytes}
    (hne : chunks.length ≠ 0) :
    merkleize_progressive H chunks n = some r ↔
      ∃ a, merkleize H (chunks.take n) n = some a ∧
      ∃ b, merkleize_progressive H (chunks.drop n) (n * 4) = some b ∧
        hash_nodes H a b = some r := by
  grind [merkleize_progressive, Option.bind_eq_some_iff]

theorem merkleize_progressive_inj (subtrees : Nat)
    {chunks chunks' : List Bytes} {n : Nat} {r : Bytes}
    (hle : chunks.length ≤ subtrees) (hl : chunks.length = chunks'.length)
    (h : merkleize_progressive H chunks n = some r)
    (h' : merkleize_progressive H chunks' n = some r)
    (hc : merkleize_progressive_collision H subtrees chunks chunks' n = none) :
    chunks = chunks' := by
  match chunks, chunks', subtrees with
  | [], [], _ => rfl
  | c :: chunks, c' :: chunks', subtrees + 1 =>
    obtain ⟨a, ha, b, hb, hr⟩ := (merkleize_progressive_eq_some (by simp)).1 h
    obtain ⟨a', ha', b', hb', hr'⟩ := (merkleize_progressive_eq_some (by simp)).1 h'
    simp only [merkleize_progressive_collision, orElse_eq_none, ha, ha', hb, hb', both_some] at hc
    obtain ⟨rfl, rfl⟩ := hash_nodes_inj hr hr' hc.1
    have htake := merkleize_inj (by simp [hl]) ha ha' hc.2.1
    have hdrop := merkleize_progressive_inj subtrees (by grind [merkleize, merkleize.loop])
      (by simp [hl]) hb hb' hc.2.2
    grind [List.take_append_drop]

/-- `merkleize_progressive` has a result if `num_leaves` is a power of 4, as it is in every call. -/
theorem merkleize_progressive_isSome (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) (k : Nat)
    {chunks : List Bytes}
    (h : ∀ x ∈ chunks, x.length = BYTES_PER_CHUNK) :
    ∃ r, merkleize_progressive H chunks (4 ^ k) = some r ∧ r.length = BYTES_PER_CHUNK := by
  by_cases hne : chunks.length = 0
  · exact ⟨pad [], by grind [merkleize_progressive], pad_length (by simp)⟩
  · have h4 : (4 : Nat) ^ k = 2 ^ (2 * k) := by rw [Nat.pow_mul]
    have := merkleize_isSome hH (chunks := chunks.take (4 ^ k)) (k := 2 * k) (by grind) (by grind)
    have := merkleize_progressive_isSome hH (k + 1) (chunks := chunks.drop (4 ^ k)) (by grind)
    grind [merkleize_progressive, hash_nodes]
termination_by chunks.length
decreasing_by grind

end SigHash
