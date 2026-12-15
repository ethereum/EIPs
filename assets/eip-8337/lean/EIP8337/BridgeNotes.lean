import EIP8337.BridgeSim

/-!
# The bridge: the notes are right

Along a path with notes, the entry noted is where the subroutine was
entered, the depth noted is the depth there, and the notes beside each
return address are those of the call that pushed it.  So what `Ann`
reads off the notes is what `Spec` says in the EIP's words.
-/

namespace EIP8337

variable {code : Code}

theorem arrive_calldest {j d e ed : Nat} {rs : List Ann.Return} (hc : opAt code j = CALLDEST) :
    Ann.arrive code j d e ed rs
      = { pc := j, depth := d, entry := j, entryDepth := d, returnStack := rs } := by
  simp [Ann.arrive, hc]

theorem arrive_other {j d e ed : Nat} {rs : List Ann.Return} (hc : opAt code j ≠ CALLDEST) :
    Ann.arrive code j d e ed rs
      = { pc := j, depth := d, entry := e, entryDepth := ed, returnStack := rs } := by
  simp [Ann.arrive, hc]

theorem within_erase {s t : Ann.State} (h : Ann.Within code s t) :
    Within code (erase s) (erase t) := by
  induction h with
  | here => exact Within.here
  | step _ hst hsuf ih =>
    obtain ⟨above, hu⟩ := hsuf
    refine Within.step ih (sim hst) ⟨above.map (·.address), ?_⟩
    show List.map (fun r : Ann.Return => r.address) _ = _
    rw [hu, List.map_append]
    rfl

/-- The notes of `s` are right: its subroutine was entered at `a`. -/
structure ActJ (code : Code) (s a : Ann.State) : Prop where
  path : Ann.Path code a
  enters : Enters code s.entry (erase a)
  depth : a.depth = s.entryDepth
  stays : Stays code (erase a) (erase s)

/-- The notes beside the return addresses on a stack are right, for a
path now at `x`. -/
inductive FramesJ (code : Code) : List Ann.Return → Ann.State → Prop
  | nil {x : Ann.State} : FramesJ code [] x
  | cons {f : Ann.Return} {rest : List Ann.Return} {x t c a : Ann.State} :
      Ann.Path code t → opAt code t.pc = CALLSUB → Ann.ControlFlow code t c →
      c.returnStack = f :: rest → c.pc = f.callee → c.depth = f.depth →
      Within code (erase c) (erase x) →
      t.entry = f.entry → t.entryDepth = f.entryDepth → t.returnStack = rest →
      ActJ code t a → FramesJ code rest t → FramesJ code (f :: rest) x

theorem framesJ_inv {f : Ann.Return} {rest : List Ann.Return} {x : Ann.State}
    (h : FramesJ code (f :: rest) x) :
    ∃ t c a, Ann.Path code t ∧ opAt code t.pc = CALLSUB ∧ Ann.ControlFlow code t c
      ∧ c.returnStack = f :: rest ∧ c.pc = f.callee ∧ c.depth = f.depth
      ∧ Within code (erase c) (erase x)
      ∧ t.entry = f.entry ∧ t.entryDepth = f.entryDepth ∧ t.returnStack = rest
      ∧ ActJ code t a ∧ FramesJ code rest t := by
  cases h with
  | cons h1 h2 h3 h4 h5 h6 h7 h8 h9 h10 h11 h12 =>
    exact ⟨_, _, _, h1, h2, h3, h4, h5, h6, h7, h8, h9, h10, h11, h12⟩

theorem framesJ_step {L : List Ann.Return} {x y : Ann.State} (h : FramesJ code L x)
    (hst : ControlFlow code (erase x) (erase y))
    (hsuf : ∃ above, (erase y).returnStack = above ++ L.map (·.address)) :
    FramesJ code L y := by
  cases L with
  | nil => exact FramesJ.nil
  | cons f rest =>
    obtain ⟨t, c, a, h1, h2, h3, h4, h5, h6, hW, h8, h9, h10, h11, h12⟩ := framesJ_inv h
    obtain ⟨above, hy⟩ := hsuf
    refine FramesJ.cons h1 h2 h3 h4 h5 h6 (Within.step hW hst ⟨above, ?_⟩) h8 h9 h10 h11 h12
    rw [hy]
    show _ = above ++ List.map (·.address) c.returnStack
    rw [h4]

theorem framesJ_within {L : List Ann.Return} {x y : Ann.State} (h : FramesJ code L x)
    (hW : Within code (erase x) (erase y))
    (hx : (erase x).returnStack = L.map (·.address)) : FramesJ code L y := by
  cases L with
  | nil => exact FramesJ.nil
  | cons f rest =>
    obtain ⟨t, c, a, h1, h2, h3, h4, h5, h6, hWc, h8, h9, h10, h11, h12⟩ := framesJ_inv h
    refine FramesJ.cons h1 h2 h3 h4 h5 h6 (bare_within_trans hWc ⟨[], ?_⟩ hW) h8 h9 h10 h11 h12
    rw [hx]
    show _ = [] ++ List.map (·.address) c.returnStack
    rw [h4]
    rfl

theorem actJ_arrive {j d e ed : Nat} {rs : List Ann.Return} {a : Ann.State}
    (ht : Ann.Path code (Ann.arrive code j d e ed rs))
    (hpa : Ann.Path code a) (hen : Enters code e (erase a)) (hd : a.depth = ed)
    (hstay : opAt code j ≠ CALLDEST →
      Stays code (erase a) (erase (Ann.arrive code j d e ed rs))) :
    ∃ a', ActJ code (Ann.arrive code j d e ed rs) a' := by
  by_cases hc : opAt code j = CALLDEST
  · refine ⟨Ann.arrive code j d e ed rs, ht, ?_, ?_, Stays.here⟩
    · have hp := path_erase ht
      rw [arrive_calldest hc] at hp ⊢
      exact ⟨hp, rfl, Or.inr hc⟩
    · rw [arrive_calldest hc]
  · refine ⟨a, hpa, ?_, ?_, hstay hc⟩
    · rw [arrive_other hc]
      exact hen
    · rw [arrive_other hc]
      exact hd

/-- Along a path with notes, the notes are right.  (Given that every
call's destination is a `CALLDEST`, which both statements of
Constraint 3 say.) -/
theorem annJ (hc3 : Ann.Constraint3 code) {s : Ann.State} (hs : Ann.Path code s) :
    (∃ a, ActJ code s a) ∧ FramesJ code s.returnStack s := by
  induction hs with
  | first =>
    exact ⟨⟨Ann.start, Ann.Path.first, ⟨Path.first, rfl, Or.inl rfl⟩, rfl, Stays.here⟩,
      FramesJ.nil⟩
  | @step s t hs hst ih =>
    obtain ⟨⟨a, hA⟩, hF⟩ := ih
    have ht : Ann.Path code t := Ann.Path.step hs hst
    have hb := sim hst
    cases hst with
    | fall hpc hterm =>
      refine ⟨actJ_arrive ht hA.path hA.enters hA.depth (fun hnc =>
        Stays.step hA.stays hb (by simp [erase, arrive_returnStack])
          (by simpa [erase_arrive] using hnc)), ?_⟩
      rw [arrive_returnStack]
      exact framesJ_step hF hb ⟨[], by simp [erase_arrive]⟩
    | jump hop hdest =>
      refine ⟨actJ_arrive ht hA.path hA.enters hA.depth (fun hnc =>
        Stays.step hA.stays hb (by simp [erase, arrive_returnStack])
          (by simpa [erase_arrive] using hnc)), ?_⟩
      rw [arrive_returnStack]
      exact framesJ_step hF hb ⟨[], by simp [erase_arrive]⟩
    | call hop hdest =>
      have hpc : s.pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
      obtain ⟨d', hd', _, _, hcd⟩ := hc3 s.pc ⟨s, hs, rfl, hpc⟩ hop
      rw [hdest] at hd'
      cases hd'
      exact ⟨⟨_, ht, ⟨path_erase ht, rfl, Or.inr hcd⟩, rfl, Stays.here⟩,
        FramesJ.cons hs hop (Ann.ControlFlow.call hop hdest) rfl rfl rfl Within.here
          rfl rfl rfl hA hF⟩
    | ret hop hfr =>
      rename_i f rest
      rw [hfr] at hF
      obtain ⟨tc, c, ac, hPt, hopc, hstc, hcrs, hcpc, hcd, hW, he, hed, htrs, hAc, hFrest⟩ :=
        framesJ_inv hF
      have hbc := sim hstc
      have hret : Returns code (erase c) (erase s) := by
        refine ⟨hW, hop, ?_⟩
        show List.map (·.address) s.returnStack = List.map (·.address) c.returnStack
        rw [hfr, hcrs]
      have hsuf : ∃ above, (erase c).returnStack = above ++ (erase tc).returnStack := by
        refine ⟨[f.address], ?_⟩
        show List.map (·.address) c.returnStack = [f.address] ++ List.map (·.address) tc.returnStack
        rw [hcrs, htrs]
        rfl
      have w2 := bare_within_trans (Within.step Within.here hbc hsuf) hsuf hW
      have hWtt : Within code (erase tc) (erase (Ann.arrive code f.address s.depth f.entry
          f.entryDepth rest)) :=
        Within.step w2 hb ⟨[], by simp [erase, arrive_returnStack, htrs]⟩
      refine ⟨actJ_arrive ht hAc.path (by rw [← he]; exact hAc.enters) (hAc.depth.trans hed)
        (fun hnc => Stays.over hAc.stays hopc hbc hret hb (by simpa [erase_arrive] using hnc)),
        ?_⟩
      rw [arrive_returnStack]
      refine framesJ_within hFrest hWtt ?_
      show List.map (·.address) tc.returnStack = List.map (·.address) rest
      rw [htrs]

/-! ## What the notes say, in the EIP's words -/

theorem ann_stackOffset (hc3 : Ann.Constraint3 code) {pc : Nat} {o : Int}
    (h : Ann.StackOffset code pc o) : StackOffset code pc o := by
  obtain ⟨s, hs, hpc, hlt, ho⟩ := h
  obtain ⟨⟨a, hA⟩, _⟩ := annJ hc3 hs
  refine ⟨s.entry, erase a, erase s, hA.enters, hA.stays, hpc, hlt, ?_⟩
  have hd := hA.depth
  unfold Ann.State.stackOffset at ho
  show o = (s.depth : Int) - (a.depth : Int)
  omega

theorem ann_subroutine (hc3 : Ann.Constraint3 code) {e pc : Nat}
    (h : Ann.Subroutine code e pc) : Subroutine code e pc := by
  obtain ⟨s, hs, he, hpc, hlt⟩ := h
  obtain ⟨⟨a, hA⟩, _⟩ := annJ hc3 hs
  exact ⟨erase a, erase s, by rw [← he]; exact hA.enters, hA.stays, hpc, hlt⟩

theorem ann_net (hc3 : Ann.Constraint3 code) {e : Nat} {v : Int}
    (h : Ann.NetStackEffect code e v) : NetStackEffect code e v := by
  obtain ⟨s, f, rest, hs, hop, hfr, hfe, hv⟩ := h
  obtain ⟨_, hF⟩ := annJ hc3 hs
  rw [hfr] at hF
  obtain ⟨tc, c, ac, hPt, hopc, hstc, hcrs, hcpc, hcd, hW, _⟩ := framesJ_inv hF
  refine ⟨erase tc, erase c, erase s, path_erase hPt, hopc, sim hstc, ?_, ⟨hW, hop, ?_⟩, ?_⟩
  · show c.pc = e
    rw [hcpc, hfe]
  · show List.map (·.address) s.returnStack = List.map (·.address) c.returnStack
    rw [hfr, hcrs]
  · show v = (s.depth : Int) - (c.depth : Int)
    rw [hcd]
    exact hv

theorem ann_reaches (hc3 : Ann.Constraint3 code) {e : Nat} {d : Int}
    (h : Ann.Demand code e d) : Reaches code e d := by
  obtain ⟨s, t, hs, he, hw, hlt, hd⟩ := h
  obtain ⟨⟨a, hA⟩, _⟩ := annJ hc3 hs
  refine ⟨erase a, erase t, by rw [← he]; exact hA.enters, ?_, hlt, ?_⟩
  · exact bare_within_trans (stays_within hA.stays) ⟨[], by rw [stays_rs hA.stays]; rfl⟩
      (within_erase hw)
  · have h1 := hA.depth
    show d = (a.depth : Int) - ((t.depth : Int) - ((infoAt code t.pc).pops : Int))
    omega

end EIP8337
