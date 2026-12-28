import EIP8337.Paths

/-!
# Witnesses

What the notes of the reference algorithm stand for, in terms of
*paths*.  Each is a statement about every arrival at an *entry*: from
any path that has just arrived there, a continuation exists.  The
algorithm extends these one step of *control flow* at a time, so no
path is ever replayed.

Used by the proof that the algorithm is complete.
-/

namespace EIP8337
open Ann

variable {code : Code}

/-- `a` is a path state that has just arrived at the entry `e`. -/
def AtEntry (code : Code) (e : Nat) (a : State) : Prop :=
  Path code a ∧ a.pc = e ∧ a.entry = e ∧ a.entryDepth = a.depth

/-- Some path arrives at the entry `e`. -/
def Ent (code : Code) (e : Nat) : Prop := ∃ a, AtEntry code e a

/-- From every arrival at `e`, control reaches `pc` in `e`'s own
subroutine, `o` above the depth at the entry. -/
def Reach (code : Code) (e pc : Nat) (o : Int) : Prop :=
  ∀ a, AtEntry code e a → ∃ t, Within code a t ∧ t.pc = pc ∧ t.entry = e
    ∧ t.returnStack = a.returnStack ∧ t.entryDepth = a.entryDepth
    ∧ (t.depth : Int) - (a.depth : Int) = o

/-- From every arrival at `e`, control passes to `pc`, `o` above the
depth at the entry: the arrival there is still to be made. -/
def ReachPre (code : Code) (e pc : Nat) (o : Int) : Prop :=
  ∀ a, AtEntry code e a →
    ∃ d : Nat, Within code a (arrive code pc d e a.entryDepth a.returnStack)
      ∧ (d : Int) - (a.depth : Int) = o

/-- From every arrival at `p`, control arrives at the entry `e`, `d`
above: by a jump, by falling, or by a call. -/
def ParW (code : Code) (p e : Nat) (d : Int) : Prop :=
  ∀ a, AtEntry code p a → ∃ a', AtEntry code e a' ∧ Within code a a'
    ∧ (∃ above, a'.returnStack = above ++ a.returnStack)
    ∧ (a'.depth : Int) - (a.depth : Int) = d

/-- The same, by a jump or by falling: no return address is added. -/
def LinkW (code : Code) (p e : Nat) (d : Int) : Prop :=
  ∀ a, AtEntry code p a → ∃ a', AtEntry code e a' ∧ Within code a a'
    ∧ a'.returnStack = a.returnStack ∧ (a'.depth : Int) - (a.depth : Int) = d

/-- From every arrival at `e`, control reaches a `RETURNSUB` that
returns from it, `v` above the depth at the entry. -/
def RetW (code : Code) (e : Nat) (v : Int) : Prop :=
  ∀ a, AtEntry code e a → ∃ t, Within code a t ∧ opAt code t.pc = RETURNSUB
    ∧ t.returnStack = a.returnStack ∧ (t.depth : Int) - (a.depth : Int) = v

/-- From every arrival at `x`, some instruction reaches `n` items
below the depth at the entry. -/
def DemW (code : Code) (x n : Nat) : Prop :=
  ∀ a, AtEntry code x a → ∃ t, Within code a t ∧ t.pc < code.size
    ∧ (a.depth : Int) - ((t.depth : Int) - ((infoAt code t.pc).pops : Int)) = (n : Int)

theorem atEntry_start : AtEntry code 0 start := ⟨Path.first, rfl, rfl, rfl⟩

theorem arrive_self {e : Nat} {a : State} (h1 : a.pc = e) (h2 : a.entry = e)
    (h3 : a.entryDepth = a.depth) :
    arrive code e a.depth e a.entryDepth a.returnStack = a := by
  cases a with
  | mk pc depth entry entryDepth rs =>
    simp only at h1 h2 h3
    subst h1
    subst h2
    subst h3
    unfold arrive
    split <;> rfl

theorem reachPre_self {e : Nat} : ReachPre code e e 0 := by
  intro a ha
  obtain ⟨_, h1, h2, h3⟩ := ha
  refine ⟨a.depth, ?_, by omega⟩
  rw [arrive_self h1 h2 h3]
  exact Within.here

theorem reach_self {e : Nat} : Reach code e e 0 := by
  intro a ha
  obtain ⟨_, h1, h2, _⟩ := ha
  exact ⟨a, Within.here, h1, h2, rfl, rfl, by omega⟩

theorem reach_of_pre {e pc : Nat} {o : Int} (hc : opAt code pc ≠ CALLDEST)
    (h : ReachPre code e pc o) : Reach code e pc o := by
  intro a ha
  obtain ⟨d, hw, hd⟩ := h a ha
  have heq : arrive code pc d e a.entryDepth a.returnStack
      = { pc := pc, depth := d, entry := e, entryDepth := a.entryDepth,
          returnStack := a.returnStack } := by
    unfold arrive
    rw [ite_eq_right hc]
  rw [heq] at hw
  exact ⟨_, hw, rfl, rfl, rfl, rfl, hd⟩

theorem linkW_of_pre {e pc : Nat} {o : Int} (hc : opAt code pc = CALLDEST)
    (h : ReachPre code e pc o) : LinkW code e pc o := by
  intro a ha
  obtain ⟨d, hw, hd⟩ := h a ha
  have heq : arrive code pc d e a.entryDepth a.returnStack
      = { pc := pc, depth := d, entry := pc, entryDepth := d,
          returnStack := a.returnStack } := by
    unfold arrive
    rw [ite_eq_left hc]
  rw [heq] at hw
  exact ⟨_, ⟨within_path ha.1 hw, rfl, rfl, rfl⟩, hw, rfl, hd⟩

theorem parW_of_linkW {p e : Nat} {d : Int} (h : LinkW code p e d) : ParW code p e d := by
  intro a ha
  obtain ⟨a', h1, h2, h3, h4⟩ := h a ha
  exact ⟨a', h1, h2, ⟨[], by rw [h3]; rfl⟩, h4⟩

theorem ent_of_linkW {p e : Nat} {d : Int} (h : LinkW code p e d) (hp : Ent code p) :
    Ent code e := by
  obtain ⟨a, ha⟩ := hp
  obtain ⟨a', h1, _⟩ := h a ha
  exact ⟨a', h1⟩

theorem ent_of_parW {p e : Nat} {d : Int} (h : ParW code p e d) (hp : Ent code p) :
    Ent code e := by
  obtain ⟨a, ha⟩ := hp
  obtain ⟨a', h1, _⟩ := h a ha
  exact ⟨a', h1⟩

section valid

variable {limit : Nat} (hv : Valid code limit)
include hv

/-- Falling through to the next instruction. -/
theorem reach_fall {e pc : Nat} {o : Int} (hr : Reach code e pc o) (hpc : pc < code.size)
    (hterm : (infoAt code pc).term = false) :
    ReachPre code e (pc + (infoAt code pc).size) (offAfter code pc o) := by
  intro a ha
  obtain ⟨t, hw, h1, h2, h3, h4, h5⟩ := hr a ha
  have hpt : Path code t := within_path ha.1 hw
  have hle : (infoAt code t.pc).pops ≤ t.depth := hv.c5.items t hpt (by rw [h1]; exact hpc)
  have hst := ControlFlow.fall (code := code) (s := t) (by rw [h1]; exact hpc)
    (by rw [h1]; exact hterm)
  have hw' := Within.step hw hst ⟨[], by simp [arrive_returnStack, h3]⟩
  rw [h1, h2, h3, h4] at hw'
  refine ⟨_, hw', ?_⟩
  rw [h1] at hle
  unfold offAfter
  omega

/-- A jump. -/
theorem reach_jump {e pc dest : Nat} {o : Int} (hr : Reach code e pc o)
    (hop : opAt code pc = JUMP ∨ opAt code pc = JUMPI)
    (hd : destination code pc = some dest) :
    ReachPre code e dest (offAfter code pc o) := by
  intro a ha
  obtain ⟨t, hw, h1, h2, h3, h4, h5⟩ := hr a ha
  have hpc := lt_of_jump hop
  have hpt : Path code t := within_path ha.1 hw
  have hle : (infoAt code t.pc).pops ≤ t.depth := hv.c5.items t hpt (by rw [h1]; exact hpc)
  have hst := ControlFlow.jump (code := code) (s := t) (dest := dest) (by rw [h1]; exact hop)
    (by rw [h1]; exact hd)
  have hw' := Within.step hw hst ⟨[], by simp [arrive_returnStack, h3]⟩
  rw [h1, h2, h3, h4] at hw'
  refine ⟨_, hw', ?_⟩
  rw [h1] at hle
  have hp0 : (infoAt code pc).pushes = 0 := by
    unfold infoAt
    rcases hop with h | h <;> (rw [h]; decide)
  unfold offAfter
  rw [hp0]
  omega

/-- A call: control arrives at the callee's entry. -/
theorem reach_call {e pc dest : Nat} {o : Int} (hr : Reach code e pc o)
    (hop : opAt code pc = CALLSUB) (hd : destination code pc = some dest) :
    ParW code e dest (offAfter code pc o) := by
  intro a ha
  obtain ⟨t, hw, h1, h2, h3, h4, h5⟩ := hr a ha
  have hpc : pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
  have hpt : Path code t := within_path ha.1 hw
  have hle : (infoAt code t.pc).pops ≤ t.depth := hv.c5.items t hpt (by rw [h1]; exact hpc)
  have hinfo : infoAt code pc = ⟨1, 1, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_callsub
  rw [h1, hinfo] at hle
  have hst := ControlFlow.call (code := code) (s := t) (dest := dest) (by rw [h1]; exact hop)
    (by rw [h1]; exact hd)
  refine ⟨_, ⟨Path.step hpt hst, rfl, rfl, rfl⟩, Within.step hw hst ⟨[_], by rw [← h3]; rfl⟩,
    ⟨[_], by rw [← h3]; rfl⟩, ?_⟩
  have hoa : offAfter code pc o = o - 1 := by
    unfold offAfter
    rw [hinfo]
    simp
  rw [hoa]
  show ((t.depth - 1 : Nat) : Int) - (a.depth : Int) = o - 1
  have hle' : 1 ≤ t.depth := hle
  omega

/-- The return from a call, once the callee is known to return. -/
theorem reach_return {c pc d : Nat} {o v : Int} (hr : Reach code c pc o)
    (hop : opAt code pc = CALLSUB) (hd : destination code pc = some d)
    (hret : RetW code d v) :
    ReachPre code c (pc + 1) (offAfter code pc o + v) := by
  intro a ha
  obtain ⟨t, hw, h1, h2, h3, h4, h5⟩ := hr a ha
  have hpc : pc < code.size := lt_of_opAt_ne_zero (by rw [hop]; decide)
  have hpt : Path code t := within_path ha.1 hw
  have hle : (infoAt code t.pc).pops ≤ t.depth := hv.c5.items t hpt (by rw [h1]; exact hpc)
  have hinfo : infoAt code pc = ⟨1, 1, 0, true⟩ := by
    unfold infoAt
    rw [hop]
    exact info_callsub
  rw [h1, hinfo] at hle
  have hle' : 1 ≤ t.depth := hle
  have hst := ControlFlow.call (code := code) (s := t) (dest := d) (by rw [h1]; exact hop)
    (by rw [h1]; exact hd)
  have hw1 := Within.step hw hst ⟨[_], by rw [← h3]; rfl⟩
  obtain ⟨t2, hw2, hop2, hrs2, hv2⟩ := hret _ ⟨Path.step hpt hst, rfl, rfl, rfl⟩
  have hw3 := within_trans hw1 ⟨[_], by rw [← h3]; rfl⟩ hw2
  have hst2 := ControlFlow.ret (code := code) (s := t2) hop2 hrs2
  have hw4 := Within.step hw3 hst2 ⟨[], by simp [arrive_returnStack, h3]⟩
  simp only [h1, h2, h3, h4] at hw4
  refine ⟨_, hw4, ?_⟩
  have hoa : offAfter code pc o = o - 1 := by
    unfold offAfter
    rw [hinfo]
    simp
  rw [hoa]
  have hv2' : (t2.depth : Int) - ((t.depth - 1 : Nat) : Int) = v := hv2
  omega

/-- A demand is within the limit. -/
theorem demW_le {e n : Nat} (he : Ent code e) (hd : DemW code e n) : n ≤ limit := by
  obtain ⟨a, ha⟩ := he
  obtain ⟨t, hw, hlt, hdem⟩ := hd a ha
  have h := hv.c5.demand e (n : Int) ⟨a, t, ha.1, ha.2.2.1, hw, hlt, by rw [ha.2.2.2]; omega⟩
  omega

/-- Top-level code demands nothing. -/
theorem demW_start {n : Nat} (hd : DemW code 0 n) : n = 0 := by
  obtain ⟨t, hw, hlt, hdem⟩ := hd start atEntry_start
  have h := hv.c5.items t (within_path Path.first hw) hlt
  have h0 : (start.depth : Int) = 0 := rfl
  omega

/-- An entry returns with one net stack effect. -/
theorem retW_unique {e : Nat} {v w : Int} (he : Ent code e) (h1 : RetW code e v)
    (h2 : RetW code e w) : v = w := by
  obtain ⟨a, ha⟩ := he
  obtain ⟨t1, hw1, hop1, hrs1, hv1⟩ := h1 a ha
  obtain ⟨t2, hw2, hop2, hrs2, hv2⟩ := h2 a ha
  cases hrs : a.returnStack with
  | nil =>
    exact absurd (by rw [hrs1, hrs]) (hv.c5.address t1 (within_path ha.1 hw1) hop1)
  | cons f rest =>
    have h := hv.c4.net f.callee _ _
      ⟨t1, f, rest, within_path ha.1 hw1, hop1, by rw [hrs1, hrs], rfl, rfl⟩
      ⟨t2, f, rest, within_path ha.1 hw2, hop2, by rw [hrs2, hrs], rfl, rfl⟩
    omega

/-- No `RETURNSUB` is reached from an arrival with no return address. -/
theorem retW_top {e : Nat} {v : Int} {a : State} (ha : AtEntry code e a)
    (hrs : a.returnStack = []) (h : RetW code e v) : False := by
  obtain ⟨t, hw, hop, hrs1, _⟩ := h a ha
  exact hv.c5.address t (within_path ha.1 hw) hop (by rw [hrs1, hrs])

/-- An instruction is reached at one stack offset, in one subroutine. -/
theorem reach_unique {e e' pc : Nat} {o o' : Int} (he : Ent code e) (hr : Reach code e pc o)
    (he' : Ent code e') (hr' : Reach code e' pc o') (hpc : pc < code.size) :
    o = o' ∧ e = e' := by
  obtain ⟨a, ha⟩ := he
  obtain ⟨a', ha'⟩ := he'
  obtain ⟨t, hw, h1, h2, _, h4, h5⟩ := hr a ha
  obtain ⟨t', hw', h1', h2', _, h4', h5'⟩ := hr' a' ha'
  have hp := within_path ha.1 hw
  have hp' := within_path ha'.1 hw'
  have ho := hv.c4.offset pc _ _ ⟨t, hp, h1, hpc, rfl⟩ ⟨t', hp', h1', hpc, rfl⟩
  have he := hv.c4.one pc _ _ ⟨t, hp, rfl, h1, hpc⟩ ⟨t', hp', rfl, h1', hpc⟩
  have e3 := ha.2.2.2
  have e3' := ha'.2.2.2
  unfold State.stackOffset at ho
  refine ⟨by omega, ?_⟩
  rw [← h2, ← h2']
  exact he

end valid

theorem retW_of_reach {e pc : Nat} {o : Int} (hr : Reach code e pc o)
    (hop : opAt code pc = RETURNSUB) : RetW code e o := by
  intro a ha
  obtain ⟨t, hw, h1, _, h3, _, h5⟩ := hr a ha
  exact ⟨t, hw, by rw [h1]; exact hop, h3, h5⟩

theorem retW_link {e j : Nat} {d v : Int} (hl : LinkW code e j d) (hr : RetW code j v) :
    RetW code e (d + v) := by
  intro a ha
  obtain ⟨a', ha', hw1, hrs, hd⟩ := hl a ha
  obtain ⟨t, hw2, hop, hrs2, hv⟩ := hr a' ha'
  exact ⟨t, within_trans hw1 ⟨[], by rw [hrs]; rfl⟩ hw2, hop, by rw [hrs2, hrs], by omega⟩

theorem demW_of_reach {e pc n : Nat} {o : Int} (hr : Reach code e pc o) (hpc : pc < code.size)
    (hn : ((infoAt code pc).pops : Int) - o = (n : Int)) : DemW code e n := by
  intro a ha
  obtain ⟨t, hw, h1, _, _, _, h5⟩ := hr a ha
  exact ⟨t, hw, by rw [h1]; exact hpc, by rw [h1]; omega⟩

theorem demW_par {p e n m : Nat} {d : Int} (hp : ParW code p e d) (hd : DemW code e n)
    (hm : (n : Int) - d = (m : Int)) : DemW code p m := by
  intro a ha
  obtain ⟨a', ha', hw1, hrs, hdd⟩ := hp a ha
  obtain ⟨t, hw2, hlt, hdem⟩ := hd a' ha'
  exact ⟨t, within_trans hw1 hrs hw2, hlt, by omega⟩

end EIP8337
