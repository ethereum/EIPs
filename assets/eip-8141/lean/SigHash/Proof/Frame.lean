import SigHash.Proof.Types

/-!
# `claim_length`, signed data of a frame, and `frame_root`
-/

namespace SigHash

variable {H : Bytes → Bytes}

/-! ## `claim_length` -/

theorem claim_length_eq_some {data : Bytes} {«end» : Nat} :
    claim_length data = some «end» ↔
      ∃ k m rest, data = k :: m :: rest ∧
        32 ≤ k.toNat ∧ k.toNat ≤ 64 ∧ 32 ≤ m.toNat ∧ m.toNat ≤ 64 ∧
        k.toNat + m.toNat ≤ rest.length ∧
        (∃ x ∈ rest.take k.toNat, x ≠ 0) ∧
        2 + k.toNat + m.toNat = «end» := by
  match data with
  | [] | [_] => simp [claim_length]
  | k :: m :: rest => grind [claim_length]

theorem length_take_claim {data : Bytes} {«end» : Nat} (h : claim_length data = some «end») :
    (data.take «end»).length = «end» := by
  grind [claim_length_eq_some]

/-! ## Signed data -/

theorem signed_data_eq_some {frame : Frame} (h : frame.mode = PROOF) {data : Bytes} :
    signed_data frame = some data ↔
      ∃ «end», claim_length frame.data = some «end» ∧
      ∃ length, to_bytes (frame.data.drop «end»).length 4 .big = some length ∧
        frame.data.take «end» ++ length = data := by
  simp only [signed_data, ite_eq_left h, bind, Option.bind_eq_some_iff, Option.some.injEq]

theorem signed_data_isSome_iff {frame : Frame} (h : frame.mode = PROOF) :
    (∃ data, signed_data frame = some data) ↔
      ∃ k m rest, frame.data = k :: m :: rest ∧
        32 ≤ k.toNat ∧ k.toNat ≤ 64 ∧ 32 ≤ m.toNat ∧ m.toNat ≤ 64 ∧
        k.toNat + m.toNat ≤ rest.length ∧
        (∃ x ∈ rest.take k.toNat, x ≠ 0) ∧
        rest.length - (k.toNat + m.toNat) < 2 ^ 32 := by
  constructor
  · grind [signed_data_eq_some, claim_length_eq_some, to_bytes_eq_some]
  · rintro ⟨k, m, rest, hdata, h1, h2, h3, h4, h5, h6, h7⟩
    have he := claim_length_eq_some.2 ⟨k, m, rest, hdata, h1, h2, h3, h4, h5, h6, rfl⟩
    simp only [signed_data_eq_some h, he, to_bytes_eq_some]
    grind

/-! ## `frame_root` -/

attribute [ext] FrameGasAmounts

theorem frame_field_roots_eq_some {frame : Frame} {field_roots : List Bytes} :
    frame_field_roots H frame = some field_roots ↔
      ∃ data, signed_data frame = some data ∧
      ∃ mode, uint_root frame.mode 1 = some mode ∧
      ∃ flags, uint_root frame.flags 1 = some flags ∧
      ∃ target, byte_vector_root frame.target 20 = some target ∧
      ∃ execution, uint_root frame.limits.execution 8 = some execution ∧
      ∃ state, uint_root frame.limits.state 8 = some state ∧
      ∃ limits, progressive_container_root H [execution, state] = some limits ∧
      ∃ value, uint_root frame.value 32 = some value ∧
      ∃ data_root, progressive_byte_list_root H data = some data_root ∧
        [mode, flags, target, limits, value, data_root] = field_roots := by
  simp only [frame_field_roots, limits_field_roots, bind, Option.bind_assoc, Option.bind_some,
    Option.bind_eq_some_iff, Option.some.injEq]

theorem frame_root_eq_some {frame : Frame} {r : Bytes} :
    frame_root H frame = some r ↔
      ∃ field_roots, frame_field_roots H frame = some field_roots ∧
      ∃ root, progressive_container_root H field_roots = some root ∧
        compatible_union_root H root 0x01 = some r := by
  unfold frame_root frame_field_roots limits_field_roots signed_data
  split <;> simp only [← Option.bind_eq_some_iff, bind, Option.bind_assoc, Option.bind_some]

theorem frame_root_length (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) {frame : Frame} {r : Bytes}
    (h : frame_root H frame = some r) :
    r.length = BYTES_PER_CHUNK := by
  grind [frame_root_eq_some, compatible_union_root_length]

/-- The same frame root means the same signed content, unless a collision is found. -/
theorem frame_root_inj {frame frame' : Frame} {r : Bytes}
    (h : frame_root H frame = some r) (h' : frame_root H frame' = some r)
    (hc : frame_root_collision H frame frame' = none) :
    signed_frame frame = signed_frame frame' := by
  obtain ⟨field_roots, hfield_roots, root, hroot, hr⟩ := frame_root_eq_some.1 h
  obtain ⟨field_roots', hfield_roots', root', hroot', hr'⟩ := frame_root_eq_some.1 h'
  obtain ⟨data, hdata, mode, hmode, flags, hflags, target, htarget, execution, hexecution,
    state, hstate, limits, hlimits, value, hvalue, data_root, hdata_root, rfl⟩ :=
    frame_field_roots_eq_some.1 hfield_roots
  obtain ⟨data', hdata', mode', hmode', flags', hflags', target', htarget', execution', hexecution',
    state', hstate', limits', hlimits', value', hvalue', data_root', hdata_root', rfl⟩ :=
    frame_field_roots_eq_some.1 hfield_roots'
  simp only [frame_root_collision, orElse_eq_none, both_some, hfield_roots, hfield_roots',
    limits_field_roots, hexecution, hexecution', hstate, hstate', bind, Option.bind_some,
    hdata, hdata'] at hc
  obtain ⟨hc_fields, hc_limits, hc_data⟩ := hc
  obtain ⟨⟩ := container_inj (by rfl) hroot hroot' hr hr' hc_fields
  obtain ⟨⟩ := progressive_container_root_inj (by rfl) hlimits hlimits' hc_limits
  have hdata_eq := progressive_byte_list_root_inj hdata_root hdata_root' hc_data
  simp only [signed_frame, hdata, hdata', hdata_eq, bind, Option.bind_some, Option.some.injEq,
    Frame.mk.injEq, and_true]
  exact ⟨uint_root_inj hmode hmode', uint_root_inj hflags hflags',
    byte_vector_root_inj htarget htarget',
    FrameGasAmounts.ext (uint_root_inj hexecution hexecution') (uint_root_inj hstate hstate'),
    uint_root_inj hvalue hvalue'⟩

theorem frame_root_isSome_iff (hH : ∀ x, (H x).length = BYTES_PER_CHUNK) (frame : Frame) :
    (∃ r, frame_root H frame = some r) ↔ frame.WellFormed := by
  constructor
  · rintro ⟨r, h⟩
    obtain ⟨_, hfield_roots, _⟩ := frame_root_eq_some.1 h
    obtain ⟨_, hdata, _, hmode, _, hflags, _, htarget, _, hexecution, _, hstate, _, _, _, hvalue,
      _, hdata_root, _⟩ := frame_field_roots_eq_some.1 hfield_roots
    have hlen := (progressive_byte_list_root_isSome_iff hH).1 ⟨_, hdata_root⟩
    exact {
      mode := uint8_root_isSome_iff.1 ⟨_, hmode⟩
      flags := uint8_root_isSome_iff.1 ⟨_, hflags⟩
      target := (byte_vector_root_isSome_iff (by decide)).1 ⟨_, htarget⟩
      execution := uint64_root_isSome_iff.1 ⟨_, hexecution⟩
      state := uint64_root_isSome_iff.1 ⟨_, hstate⟩
      value := uint256_root_isSome_iff.1 ⟨_, hvalue⟩
      claim := fun hp => (signed_data_isSome_iff hp).1 ⟨_, hdata⟩
      data := by grind [signed_data] }
  · intro wf
    obtain ⟨data, hdata, hlen⟩ : ∃ data, signed_data frame = some data ∧ data.length < 2 ^ 256 := by
      by_cases hp : frame.mode = PROOF
      · obtain ⟨data, hdata⟩ := (signed_data_isSome_iff hp).2 (wf.claim hp)
        -- The claim has at most 130 bytes, and the length of the proof takes 4.
        exact ⟨data, hdata, by grind [signed_data_eq_some, claim_length_eq_some, to_bytes_length]⟩
      · exact ⟨frame.data, by simp [signed_data, hp], wf.data hp⟩
    obtain ⟨mode, hmode⟩ := uint8_root_isSome_iff.2 wf.mode
    obtain ⟨flags, hflags⟩ := uint8_root_isSome_iff.2 wf.flags
    obtain ⟨target, htarget⟩ := (byte_vector_root_isSome_iff (by decide)).2 wf.target
    obtain ⟨execution, hexecution⟩ := uint64_root_isSome_iff.2 wf.execution
    obtain ⟨state, hstate⟩ := uint64_root_isSome_iff.2 wf.state
    obtain ⟨limits, hlimits⟩ := progressive_container_root_isSome hH
      (field_roots := [execution, state]) (by simp [BYTES_PER_CHUNK])
      (by simp [BYTES_PER_CHUNK, uint_root_length hexecution, uint_root_length hstate])
    obtain ⟨value, hvalue⟩ := uint256_root_isSome_iff.2 wf.value
    obtain ⟨data_root, hdata_root⟩ := (progressive_byte_list_root_isSome_iff hH).2 hlen
    obtain ⟨root, r, hroot, hr⟩ := container_isSome hH
      (field_roots := [mode, flags, target, limits, value, data_root]) (by simp [BYTES_PER_CHUNK])
      (by simp [BYTES_PER_CHUNK, uint_root_length hmode, uint_root_length hflags,
        byte_vector_root_length htarget, progressive_container_root_length hH hlimits,
        uint_root_length hvalue, progressive_byte_list_root_length hH hdata_root])
    have hfield_roots := frame_field_roots_eq_some.2 ⟨_, hdata, _, hmode, _, hflags, _, htarget,
      _, hexecution, _, hstate, _, hlimits, _, hvalue, _, hdata_root, rfl⟩
    exact ⟨r, frame_root_eq_some.2 ⟨_, hfield_roots, root, hroot, hr⟩⟩

theorem frame_root_eq_none {frame : Frame} (h : signed_frame frame = none) :
    frame_root H frame = none := by
  rw [Option.eq_none_iff_forall_ne_some]
  grind [signed_frame, frame_root_eq_some, frame_field_roots_eq_some]

theorem frame_root_congr {frame frame' : Frame} (h : signed_frame frame = signed_frame frame') :
    frame_root H frame = frame_root H frame' := by
  ext r
  cases hd : signed_data frame <;> cases hd' : signed_data frame' <;>
    simp_all [signed_frame, frame_root_eq_some, frame_field_roots]

end SigHash
