import SigHash.Proof.Frame

/-!
# `payload_root`, `signing_preimage` and `compute_sig_hash_40`
-/

namespace SigHash

variable {H : Bytes → Bytes}

/-! ## List comprehensions -/

section
variable {α β : Type} {f : α → Option Bytes}

theorem mapM_eq_some {f : α → Option β} {xs : List α} {rs : List β} :
    xs.mapM f = some rs ↔ xs.map f = rs.map some := by
  induction xs generalizing rs <;> cases rs <;> simp [Option.bind_eq_some_iff, *]

theorem mapM_eq_of_map_eq {f : α → Option β} {xs ys : List α} (h : xs.map f = ys.map f) :
    xs.mapM f = ys.mapM f := by
  simpa using congrArg (List.mapM id) h

theorem mapM_forall {P : Bytes → Prop} (hP : ∀ x r, f x = some r → P r)
    {xs : List α} {rs : List Bytes} (h : xs.mapM f = some rs) :
    ∀ r ∈ rs, P r := by
  induction xs generalizing rs <;> cases rs <;> grind [mapM_eq_some]

theorem mapM_isSome_iff {f : α → Option β} {xs : List α} :
    (∃ rs, xs.mapM f = some rs) ↔ ∀ x ∈ xs, ∃ r, f x = some r := by
  simp only [← Option.isSome_iff_exists]
  induction xs <;> simp [Option.isSome_bind, Option.any_eq_true, Option.isSome_iff_exists, *]

/-- `g` agrees on two lists with the same roots if it agrees on elements with the same root. -/
theorem map_eq_of_roots_eq {g : α → β} : ∀ {rs : List Bytes} {xs ys : List α},
    xs.map f = rs.map some → ys.map f = rs.map some →
      (∀ p ∈ xs.zip ys, ∀ r, f p.1 = some r → f p.2 = some r → g p.1 = g p.2) →
      xs.map g = ys.map g
  | [], [], [], _, _, _ => rfl
  | r :: rs, x :: xs, y :: ys, h, h', hg => by
    simp only [List.map_cons, List.cons.injEq, List.zip_cons_cons, List.forall_mem_cons]
      at h h' hg ⊢
    exact ⟨hg.1 r h.1 h'.1, map_eq_of_roots_eq h.2 h'.2 hg.2⟩

theorem first_eq_none {γ : Type} {f : α → α → Option γ} {xs ys : List α} :
    first f xs ys = none ↔ ∀ p ∈ xs.zip ys, f p.1 p.2 = none := by
  induction xs generalizing ys <;> cases ys <;> simp [first, *]

/-! ## `progressive_list_root([f(x) for x in xs])` -/

theorem mapM_list_root_inj {g : α → β} {xs ys : List α} {rs rs' : List Bytes} {root : Bytes}
    (h : xs.mapM f = some rs) (h' : ys.mapM f = some rs')
    (hr : progressive_list_root H rs = some root) (hr' : progressive_list_root H rs' = some root)
    (hc : progressive_list_root_collision H rs rs' = none)
    (hg : ∀ p ∈ xs.zip ys, ∀ r, f p.1 = some r → f p.2 = some r → g p.1 = g p.2) :
    xs.map g = ys.map g :=
  map_eq_of_roots_eq (mapM_eq_some.1 h)
    (progressive_list_root_inj hr hr' hc ▸ mapM_eq_some.1 h') hg

theorem mapM_list_root_isSome_iff (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) {P : α → Prop}
    (hP : ∀ x, (∃ r, f x = some r) ↔ P x) (hf : ∀ x r, f x = some r → r.length = BYTES_PER_CHUNK)
    {xs : List α} :
    (∃ rs r, xs.mapM f = some rs ∧ progressive_list_root H rs = some r) ↔
      xs.length < 2 ^ 256 ∧ ∀ x ∈ xs, P x := by
  simp only [← hP, ← mapM_isSome_iff]
  have (rs : List Bytes) (h : xs.mapM f = some rs) :=
    progressive_list_root_isSome_iff hH (mapM_forall hf h)
  grind [mapM_eq_some, List.length_map]

end

/-! ## `payload_root` -/

attribute [ext] FrameTxFees

/-- The same payload root means the same signed content, unless a collision is found. -/
theorem payload_root_inj {tx tx' : FrameTx} {r : Bytes}
    (h : payload_root H tx = some r) (h' : payload_root H tx' = some r)
    (hc : payload_root_collision H tx tx' = none) :
    signed_content tx = signed_content tx' := by
  simp only [payload_root, bind, Option.bind_eq_some_iff] at h h'
  obtain ⟨chain_id, hchain_id, key_roots, hkey_roots, nonce_keys, hnonce_keys, nonce, hnonce,
    sender, hsender, frame_roots₁, hframe_roots, frames, hframes, max_fee, hmax_fee,
    max_priority_fee_per_gas, hmax_priority_fee_per_gas, fees, hfees, hash_roots, hhash_roots,
    blob_versioned_hashes, hblob_versioned_hashes, root, hroot, hr⟩ := h
  obtain ⟨chain_id', hchain_id', key_roots', hkey_roots', nonce_keys', hnonce_keys', nonce',
    hnonce', sender', hsender', frame_roots₁', hframe_roots', frames', hframes', max_fee',
    hmax_fee', max_priority_fee_per_gas', hmax_priority_fee_per_gas', fees', hfees', hash_roots',
    hhash_roots', blob_versioned_hashes', hblob_versioned_hashes', root', hroot', hr'⟩ := h'
  simp only [payload_root_collision, payload_field_roots, nonce_key_roots, frame_roots,
    fees_field_roots, blob_versioned_hash_roots, bind, Option.bind_some, both_some, orElse_eq_none,
    first_eq_none, *] at hc
  obtain ⟨hc_fields, hc_keys, hc_frame_roots, hc_frames, hc_fees, hc_hashes⟩ := hc
  obtain ⟨⟩ := container_inj (by rfl) hroot hroot' hr hr' hc_fields
  have hkeys : tx.nonce_keys = tx'.nonce_keys := by
    simpa using mapM_list_root_inj (g := id) hkey_roots hkey_roots' hnonce_keys hnonce_keys'
      hc_keys fun _ _ _ => uint_root_inj
  have hframes_eq : tx.frames.map signed_frame = tx'.frames.map signed_frame :=
    mapM_list_root_inj hframe_roots hframe_roots' hframes hframes' hc_frame_roots
      fun p hm _ hx hy => frame_root_inj hx hy (hc_frames p hm)
  obtain ⟨⟩ := progressive_container_root_inj (by rfl) hfees hfees' hc_fees
  have hhashes : tx.blob_versioned_hashes = tx'.blob_versioned_hashes := by
    simpa using mapM_list_root_inj (g := id) hhash_roots hhash_roots' hblob_versioned_hashes
      hblob_versioned_hashes' hc_hashes fun _ _ _ => byte_vector_root_inj
  have hfees_eq : tx.fees = tx'.fees :=
    FrameTxFees.ext (uint_root_inj hmax_fee hmax_fee')
      (uint_root_inj hmax_priority_fee_per_gas hmax_priority_fee_per_gas')
  simp only [signed_content, uint_root_inj hchain_id hchain_id', hkeys,
    uint_root_inj hnonce hnonce', byte_vector_root_inj hsender hsender',
    mapM_eq_of_map_eq hframes_eq, hfees_eq, hhashes]

theorem payload_root_isSome_iff (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) (tx : FrameTx) :
    (∃ r, payload_root H tx = some r) ↔ tx.WellFormed := by
  have keys_iff := mapM_list_root_isSome_iff hH (xs := tx.nonce_keys)
    (fun key => uint256_root_isSome_iff (value := key)) fun _ _ h => uint_root_length h (by decide)
  have frames_iff := mapM_list_root_isSome_iff hH (xs := tx.frames) (frame_root_isSome_iff hH)
    fun _ _ => frame_root_length hH
  have hashes_iff := mapM_list_root_isSome_iff hH (xs := tx.blob_versioned_hashes)
    (fun h => byte_vector_root_isSome_iff (data := h) (size := 32) (by decide))
    fun _ _ => byte_vector_root_length
  constructor
  · rintro ⟨r, h⟩
    simp only [payload_root, bind, Option.bind_eq_some_iff] at h
    grind [FrameTx.WellFormed, uint_root, to_bytes, byte_vector_root]
  · intro wf
    obtain ⟨chain_id, hchain_id⟩ := uint256_root_isSome_iff.2 wf.chain_id
    obtain ⟨key_roots, nonce_keys, hkey_roots, hnonce_keys⟩ :=
      keys_iff.2 ⟨wf.nonce_keys_length, wf.nonce_keys⟩
    obtain ⟨nonce, hnonce⟩ := uint64_root_isSome_iff.2 wf.nonce
    obtain ⟨sender, hsender⟩ := (byte_vector_root_isSome_iff (by decide)).2 wf.sender
    obtain ⟨frame_roots₁, frames, hframe_roots, hframes⟩ :=
      frames_iff.2 ⟨wf.frames_length, wf.frames⟩
    obtain ⟨max_fee, hmax_fee⟩ := uint128_root_isSome_iff.2 wf.max_fee
    obtain ⟨max_priority_fee_per_gas, hmax_priority_fee_per_gas⟩ :=
      uint128_root_isSome_iff.2 wf.max_priority_fee_per_gas
    obtain ⟨fees, hfees⟩ := progressive_container_root_isSome hH
      (field_roots := [max_fee, max_priority_fee_per_gas]) (by simp [BYTES_PER_CHUNK])
      (by simp [BYTES_PER_CHUNK, uint_root_length hmax_fee,
        uint_root_length hmax_priority_fee_per_gas])
    obtain ⟨hash_roots, blob_versioned_hashes, hhash_roots, hblob_versioned_hashes⟩ :=
      hashes_iff.2 ⟨wf.blob_versioned_hashes_length, wf.blob_versioned_hashes⟩
    obtain ⟨root, r, hroot, hr⟩ := container_isSome hH
      (field_roots := [chain_id, nonce_keys, nonce, sender, frames, fees, blob_versioned_hashes])
      (by simp [BYTES_PER_CHUNK])
      (by simp [BYTES_PER_CHUNK, uint_root_length hchain_id,
        progressive_list_root_length hH hnonce_keys, uint_root_length hnonce,
        byte_vector_root_length hsender,
        progressive_list_root_length hH hframes, progressive_container_root_length hH hfees,
        progressive_list_root_length hH hblob_versioned_hashes])
    exact ⟨r, by simp [payload_root, *]⟩

theorem mapM_frame_root_eq_none {frames : List Frame} (h : frames.mapM signed_frame = none) :
    frames.mapM (frame_root H) = none := by
  induction frames with
  | nil => simp at h
  | cons frame frames ih =>
    cases hs : signed_frame frame <;> cases hs' : frames.mapM signed_frame <;>
      simp_all [frame_root_eq_none]

theorem mapM_frame_root_congr {frames frames' : List Frame}
    (h : frames.map signed_frame = frames'.map signed_frame) :
    frames.mapM (frame_root H) = frames'.mapM (frame_root H) := by
  induction frames generalizing frames' <;> cases frames' <;> grind [frame_root_congr]

theorem payload_root_congr {tx tx' : FrameTx} (h : signed_content tx = signed_content tx') :
    payload_root H tx = payload_root H tx' := by
  cases hs : tx.frames.mapM signed_frame <;> cases hs' : tx'.frames.mapM signed_frame
  · simp [payload_root, mapM_frame_root_eq_none hs, mapM_frame_root_eq_none hs']
  · simp [signed_content, hs, hs'] at h
  · simp [signed_content, hs, hs'] at h
  · simp only [signed_content, hs, hs', bind, Option.bind_some, Option.some.injEq,
      FrameTx.mk.injEq] at h
    have := mapM_frame_root_congr (H := H)
      ((mapM_eq_some.1 hs).trans (h.2.2.2.2.1 ▸ (mapM_eq_some.1 hs').symm))
    simp_all [payload_root]

/-! ## `signing_preimage` and `compute_sig_hash_40` -/

/-- The same `compute_sig_hash_40` means the same signed content, unless a collision is found. -/
theorem compute_sig_hash_40_inj {tx tx' : FrameTx} {h : Bytes}
    (h₁ : compute_sig_hash_40 H tx = some h) (h₂ : compute_sig_hash_40 H tx' = some h)
    (hp : signing_preimage_collision H tx tx' = none)
    (hc : payload_root_collision H tx tx' = none) :
    signed_content tx = signed_content tx' := by
  simp only [compute_sig_hash_40, signing_preimage, bind, Option.bind_eq_some_iff,
    Option.some.injEq] at h₁ h₂
  obtain ⟨_, ⟨root, hroot, rfl⟩, hr⟩ := h₁
  obtain ⟨_, ⟨root', hroot', rfl⟩, rfl⟩ := h₂
  simp only [signing_preimage_collision, signing_preimage, hroot, hroot', bind,
    Option.bind_some, both_some] at hp
  obtain rfl : root = root' := by
    simpa using eq_of_hash_collision_eq_none hp hr
  exact payload_root_inj hroot hroot' hc

end SigHash
