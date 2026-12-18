import EIP8337.BridgeNotes

/-!
# The bridge: a path can be given its notes

A bare path that enters an entry, stays in its subroutine, or goes on
within it, is the trace of a path with notes whose notes say so.  With
`BridgeNotes.lean` this gives `valid_iff`: the two statements of
`valid` are the same.
-/

namespace EIP8337

variable {code : Code}

/-- A path with notes that stands at a `CALLDEST` has just entered there. -/
theorem ann_at_calldest {a : Ann.State} (ha : Ann.Path code a)
    (hc : opAt code a.pc = CALLDEST) : a.entry = a.pc ∧ a.entryDepth = a.depth := by
  cases ha with
  | first => exact ⟨rfl, rfl⟩
  | step hs hst =>
    cases hst with
    | fall hpc hterm =>
      rw [arrive_pc] at hc
      rw [arrive_calldest hc]
      exact ⟨rfl, rfl⟩
    | jump hop hd =>
      rw [arrive_pc] at hc
      rw [arrive_calldest hc]
      exact ⟨rfl, rfl⟩
    | call hop hd => exact ⟨rfl, rfl⟩
    | ret hop hfr =>
      rw [arrive_pc] at hc
      rw [arrive_calldest hc]
      exact ⟨rfl, rfl⟩

theorem enters_lift {e : Nat} {ab : State} (h : Enters code e ab) :
    ∃ a, Ann.Path code a ∧ erase a = ab ∧ a.entry = e ∧ a.entryDepth = a.depth := by
  obtain ⟨hp, hpc, hor⟩ := h
  rcases hor with hst | hc
  · subst hst
    exact ⟨Ann.start, Ann.Path.first, rfl, hpc, rfl⟩
  · obtain ⟨a, ha, he⟩ := path_lift hp
    have hapc : a.pc = e := by
      rw [← hpc, ← he]
      rfl
    obtain ⟨h1, h2⟩ := ann_at_calldest ha (by rw [hapc]; exact hc)
    exact ⟨a, ha, he, by rw [h1, hapc], h2⟩

theorem ann_within_suffix {c t : Ann.State} (h : Ann.Within code c t) :
    ∃ above, t.returnStack = above ++ c.returnStack := by
  cases h with
  | here => exact ⟨[], rfl⟩
  | step _ _ hsuf => exact hsuf

/-- A step with notes from a `CALLSUB` is the call. -/
theorem ann_call_inv {t c : Ann.State} (hop : opAt code t.pc = CALLSUB)
    (h : Ann.ControlFlow code t c) :
    ∃ f0, c.returnStack = f0 :: t.returnStack ∧ f0.entry = t.entry
      ∧ f0.entryDepth = t.entryDepth ∧ f0.callee = c.pc ∧ f0.depth = c.depth := by
  have hinfo : infoAt code t.pc = ⟨1, 1, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_callsub
  cases h with
  | fall hpc hterm =>
    rw [hinfo] at hterm
    simp at hterm
  | jump hj _ =>
    rcases hj with h1 | h1 <;> (rw [hop] at h1; exact absurd h1 (by decide))
  | call _ _ => exact ⟨_, rfl, rfl, rfl, rfl, rfl⟩
  | ret hr _ =>
    rw [hop] at hr
    exact absurd hr (by decide)

/-- A step with notes from a `RETURNSUB` is the return. -/
theorem ann_ret_inv {r u : Ann.State} (hop : opAt code r.pc = RETURNSUB)
    (h : Ann.ControlFlow code r u) :
    ∃ f rest, r.returnStack = f :: rest
      ∧ u = Ann.arrive code f.address r.depth f.entry f.entryDepth rest := by
  have hinfo : infoAt code r.pc = ⟨1, 0, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_returnsub
  cases h with
  | fall hpc hterm =>
    rw [hinfo] at hterm
    simp at hterm
  | jump hj _ =>
    rcases hj with h1 | h1 <;> (rw [hop] at h1; exact absurd h1 (by decide))
  | call hc _ =>
    rw [hop] at hc
    exact absurd hc (by decide)
  | ret _ hfr => exact ⟨_, _, hfr, rfl⟩

/-- Going on within, with the notes. -/
theorem within_lift {c : Ann.State} (hc : Ann.Path code c) {rb : State}
    (h : Within code (erase c) rb) :
    ∃ r, Ann.Path code r ∧ erase r = rb ∧ Ann.Within code c r := by
  induction h with
  | here => exact ⟨c, hc, rfl, Ann.Within.here⟩
  | @step tb ub _ hst hsuf ih =>
    obtain ⟨t, ht, het, hw⟩ := ih
    obtain ⟨u, hu, heu⟩ := sim_back hst t het
    refine ⟨u, Ann.Path.step ht hu, heu, Ann.Within.step hw hu ?_⟩
    obtain ⟨above, hab⟩ := ann_within_suffix hw
    obtain ⟨ab, hub⟩ := hsuf
    have hlenu : ub.returnStack.length = u.returnStack.length := by
      rw [← heu]
      simp [erase]
    have hlenc : ub.returnStack.length = ab.length + c.returnStack.length := by
      rw [hub]
      simp [erase]
    cases hu with
    | fall hpc hterm => exact ⟨above, by rw [arrive_returnStack]; exact hab⟩
    | jump hop hd => exact ⟨above, by rw [arrive_returnStack]; exact hab⟩
    | call hop hd =>
      rename_i dest
      refine ⟨({ address := t.pc + 1, entry := t.entry, entryDepth := t.entryDepth,
                 callee := dest, depth := t.depth - 1 } : Ann.Return) :: above, ?_⟩
      show _ :: t.returnStack = _ :: above ++ c.returnStack
      rw [hab]
      rfl
    | ret hop hfr =>
      rename_i f rest
      rw [arrive_returnStack] at hlenu ⊢
      cases above with
      | nil =>
        have hcr : c.returnStack = f :: rest := by
          rw [← hfr, hab]
          rfl
        rw [hcr, List.length_cons] at hlenc
        omega
      | cons g above' =>
        refine ⟨above', ?_⟩
        have h2 : f :: rest = g :: (above' ++ c.returnStack) := by
          rw [← hfr, hab]
          rfl
        exact List.tail_eq_of_cons_eq h2

/-- Staying in a subroutine, with the notes: they do not change. -/
theorem stays_lift {a : Ann.State} (ha : Ann.Path code a) {tb : State}
    (h : Stays code (erase a) tb) :
    ∃ t, Ann.Path code t ∧ erase t = tb ∧ t.entry = a.entry
      ∧ t.entryDepth = a.entryDepth ∧ t.returnStack = a.returnStack := by
  induction h with
  | here => exact ⟨a, ha, rfl, rfl, rfl, rfl⟩
  | @step tb ub _ hst hrs hnc ih =>
    obtain ⟨t, ht, het, h1, h2, h3⟩ := ih
    obtain ⟨u, hu, heu⟩ := sim_back hst t het
    have hnc' : opAt code u.pc ≠ CALLDEST := by
      rw [← heu] at hnc
      exact hnc
    have hlen : u.returnStack.length = t.returnStack.length := by
      have h4 := congrArg List.length hrs
      rw [← heu, ← het] at h4
      simpa [erase] using h4
    refine ⟨u, Ann.Path.step ht hu, heu, ?_⟩
    cases hu with
    | fall hpc hterm =>
      rw [arrive_pc] at hnc'
      rw [arrive_other hnc']
      exact ⟨h1, h2, h3⟩
    | jump hop hd =>
      rw [arrive_pc] at hnc'
      rw [arrive_other hnc']
      exact ⟨h1, h2, h3⟩
    | call hop hd => simp at hlen
    | ret hop hfr =>
      rw [arrive_returnStack, hfr] at hlen
      simp at hlen
  | @over tb cb rb ub _ hop hcall hret hst hnc ih =>
    obtain ⟨t, ht, het, h1, h2, h3⟩ := ih
    obtain ⟨c, hcu, hec⟩ := sim_back hcall t het
    have hopt : opAt code t.pc = CALLSUB := by
      rw [← het] at hop
      exact hop
    obtain ⟨f0, hcrs, hf1, hf2, _, _⟩ := ann_call_inv hopt hcu
    obtain ⟨r, hr, her, hwr⟩ := within_lift (Ann.Path.step ht hcu) (by rw [hec]; exact hret.1)
    obtain ⟨above, hab⟩ := ann_within_suffix hwr
    have hl : r.returnStack.length = c.returnStack.length := by
      have h4 := congrArg List.length hret.2.2
      rw [← her, ← hec] at h4
      simpa [erase] using h4
    have habove : above = [] := by
      have h5 := congrArg List.length hab
      rw [List.length_append] at h5
      exact List.eq_nil_of_length_eq_zero (by omega)
    have hrc : r.returnStack = f0 :: t.returnStack := by
      rw [hab, habove, hcrs]
      rfl
    obtain ⟨u, hu, heu⟩ := sim_back hst r her
    have hopr : opAt code r.pc = RETURNSUB := by
      have h6 := hret.2.1
      rw [← her] at h6
      exact h6
    obtain ⟨f, rest, hrf, hueq⟩ := ann_ret_inv hopr hu
    have hfe : f :: rest = f0 :: t.returnStack := by rw [← hrf, hrc]
    have hf : f = f0 := List.head_eq_of_cons_eq hfe
    have hrest : rest = t.returnStack := List.tail_eq_of_cons_eq hfe
    have hnc' : opAt code f.address ≠ CALLDEST := by
      rw [← heu, hueq] at hnc
      have h7 : opAt code (Ann.arrive code f.address r.depth f.entry f.entryDepth rest).pc
          ≠ CALLDEST := hnc
      rw [arrive_pc] at h7
      exact h7
    refine ⟨u, Ann.Path.step hr hu, heu, ?_⟩
    rw [hueq, arrive_other hnc', hf, hrest]
    exact ⟨hf1.trans h1, hf2.trans h2, h3⟩

/-! ## What the EIP's words say, of the notes -/

theorem bare_stackOffset {pc : Nat} {o : Int} (h : StackOffset code pc o) :
    Ann.StackOffset code pc o := by
  obtain ⟨e, ab, tb, hen, hst, hpc, hlt, ho⟩ := h
  obtain ⟨a, ha, hea, _, had⟩ := enters_lift hen
  obtain ⟨t, ht, het, _, h2, _⟩ := stays_lift ha (by rw [hea]; exact hst)
  refine ⟨t, ht, by rw [← hpc, ← het]; rfl, hlt, ?_⟩
  have e1 : tb.depth = t.depth := by
    rw [← het]
    rfl
  have e2 : ab.depth = a.depth := by
    rw [← hea]
    rfl
  unfold Ann.State.stackOffset
  omega

theorem bare_subroutine {e pc : Nat} (h : Subroutine code e pc) : Ann.Subroutine code e pc := by
  obtain ⟨ab, tb, hen, hst, hpc, hlt⟩ := h
  obtain ⟨a, ha, hea, hae, _⟩ := enters_lift hen
  obtain ⟨t, ht, het, h1, _, _⟩ := stays_lift ha (by rw [hea]; exact hst)
  exact ⟨t, ht, h1.trans hae, by rw [← hpc, ← het]; rfl, hlt⟩

theorem bare_net {e : Nat} {v : Int} (h : NetStackEffect code e v) :
    Ann.NetStackEffect code e v := by
  obtain ⟨tb, cb, rb, hpt, hop, hcall, hce, hret, hv⟩ := h
  obtain ⟨t, ht, het⟩ := path_lift hpt
  obtain ⟨c, hcu, hec⟩ := sim_back hcall t het
  have hopt : opAt code t.pc = CALLSUB := by
    rw [← het] at hop
    exact hop
  obtain ⟨f0, hcrs, _, _, hcal, hdep⟩ := ann_call_inv hopt hcu
  obtain ⟨r, hr, her, hwr⟩ := within_lift (Ann.Path.step ht hcu) (by rw [hec]; exact hret.1)
  obtain ⟨above, hab⟩ := ann_within_suffix hwr
  have hl : r.returnStack.length = c.returnStack.length := by
    have h4 := congrArg List.length hret.2.2
    rw [← her, ← hec] at h4
    simpa [erase] using h4
  have habove : above = [] := by
    have h5 := congrArg List.length hab
    rw [List.length_append] at h5
    exact List.eq_nil_of_length_eq_zero (by omega)
  have hrc : r.returnStack = f0 :: t.returnStack := by
    rw [hab, habove, hcrs]
    rfl
  have hopr : opAt code r.pc = RETURNSUB := by
    have h6 := hret.2.1
    rw [← her] at h6
    exact h6
  have e1 : rb.depth = r.depth := by
    rw [← her]
    rfl
  have e2 : cb.depth = c.depth := by
    rw [← hec]
    rfl
  have e3 : cb.pc = c.pc := by
    rw [← hec]
    rfl
  refine ⟨r, f0, t.returnStack, hr, hopr, hrc, by rw [hcal, ← e3, hce], ?_⟩
  rw [hdep]
  omega

theorem bare_reaches {e : Nat} {d : Int} (h : Reaches code e d) : Ann.Demand code e d := by
  obtain ⟨ab, tb, hen, hw, hlt, hd⟩ := h
  obtain ⟨a, ha, hea, hae, had⟩ := enters_lift hen
  obtain ⟨t, ht, het, hwt⟩ := within_lift ha (by rw [hea]; exact hw)
  have e1 : tb.depth = t.depth := by
    rw [← het]
    rfl
  have e2 : ab.depth = a.depth := by
    rw [← hea]
    rfl
  have e3 : tb.pc = t.pc := by
    rw [← het]
    rfl
  refine ⟨a, t, ha, hae, hwt, by rw [← e3]; exact hlt, ?_⟩
  rw [← e3]
  omega

/-- **The two statements of `valid` are the same.** -/
theorem valid_iff (code : Code) (limit : Nat) : Valid code limit ↔ Ann.Valid code limit := by
  constructor
  · intro h
    have c3 : Ann.Constraint3 code := fun pc hr hop => h.c3 pc (reachable_iff.mpr hr) hop
    exact
      { nonempty := h.nonempty
        c1 := fun pc hr => h.c1 pc (reachable_iff.mpr hr)
        c2 := fun pc hr hop => h.c2 pc (reachable_iff.mpr hr) hop
        c3 := c3
        c4 :=
          { offset := fun pc o o' h1 h2 =>
              h.c4.offset pc o o' (ann_stackOffset c3 h1) (ann_stackOffset c3 h2)
            net := fun e v v' h1 h2 => h.c4.net e v v' (ann_net c3 h1) (ann_net c3 h2)
            one := fun pc e e' h1 h2 =>
              h.c4.one pc e e' (ann_subroutine c3 h1) (ann_subroutine c3 h2) }
        c5 :=
          { items := fun s hs hpc => h.c5.items (erase s) (path_erase hs) hpc
            address := fun s hs hop hnil => h.c5.address (erase s) (path_erase hs) hop (by
              show List.map (fun r : Ann.Return => r.address) s.returnStack = []
              rw [hnil]
              rfl)
            demand := fun e d hd => h.c5.demand e d (ann_reaches c3 hd) } }
  · intro h
    exact
      { nonempty := h.nonempty
        c1 := fun pc hr => h.c1 pc (reachable_iff.mp hr)
        c2 := fun pc hr hop => h.c2 pc (reachable_iff.mp hr) hop
        c3 := fun pc hr hop => h.c3 pc (reachable_iff.mp hr) hop
        c4 :=
          { offset := fun pc o o' h1 h2 =>
              h.c4.offset pc o o' (bare_stackOffset h1) (bare_stackOffset h2)
            net := fun e v v' h1 h2 => h.c4.net e v v' (bare_net h1) (bare_net h2)
            one := fun pc e e' h1 h2 =>
              h.c4.one pc e e' (bare_subroutine h1) (bare_subroutine h2) }
        c5 :=
          { items := fun b hb hpc => by
              obtain ⟨s, hs, he⟩ := path_lift hb
              rw [← he] at hpc ⊢
              exact h.c5.items s hs hpc
            address := fun b hb hop hnil => by
              obtain ⟨s, hs, he⟩ := path_lift hb
              rw [← he] at hop hnil
              exact h.c5.address s hs hop (List.map_eq_nil_iff.mp hnil)
            demand := fun e d hd => h.c5.demand e d (bare_reaches hd) } }

end EIP8337
