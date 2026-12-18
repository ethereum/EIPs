import EIP8337.Measures
import EIP8337.Witness
import EIP8337.Terms

/-!
# Completeness: the witnesses the notes stand for, and settling a net

`CInv` says that everything in the notes is backed by paths.  In valid
code it holds all through the traversal, and where it holds the
algorithm has no cause to reject.
-/

namespace EIP8337
open Ann
namespace Ref

variable {code : Code} {limit : Nat}

/-- An arrival that is waiting is backed by paths. -/
structure CItem (code : Code) (it : Item) : Prop where
  ent : Ent code it.entry
  pre : ReachPre code it.entry it.pc it.offset

/-- Everything in the notes is backed by paths. -/
structure CInv (code : Code) (s : Notes) (T : Todo) (X : List Item) : Prop where
  items : ∀ it, it ∈ X ++ s.work → CItem code it
  marks : ∀ pc o e, s.visited pc = some (o, e) → Ent code e ∧ Reach code e pc o
  nets : ∀ e v, s.net e = some v → Ent code e ∧ RetW code e v
  todo : ∀ e v, (e, v) ∈ T → Ent code e ∧ RetW code e v
  req1 : ∀ d, s.required d = 1 → opAt code d = JUMPDEST ∨ opAt code d = CALLDEST
  req2 : ∀ d, s.required d = 2 → opAt code d = CALLDEST
  pend : ∀ d r oc c, (r, oc, c) ∈ s.pending d →
    ∃ pc o, r = pc + 1 ∧ oc = offAfter code pc o ∧ opAt code pc = CALLSUB
      ∧ destination code pc = some d ∧ Ent code c ∧ Reach code c pc o
  parents : ∀ j p d, (p, d) ∈ s.parents j → ParW code p j d ∧ Ent code p
  enterP : ∀ j p d, (p, d) ∈ s.enterParents j → LinkW code p j d ∧ Ent code p
  jc : ∀ e c, c ∈ s.jumpChildren e → ∃ d, LinkW code e c d
  returning : ∀ e, s.returning e = true → ∃ o, RetW code e o
  dem : ∀ x, s.inputs x ≠ 0 → DemW code x (s.inputs x)

/-- In valid code an entry that a path arrives at is inside the code. -/
theorem ent_lt (hv : Valid code limit) {e : Nat} (he : Ent code e) : e < code.size := by
  obtain ⟨a, ha⟩ := he
  obtain ⟨⟨_, _, _, hlt⟩, _⟩ := (entry_of_path hv ha.1).1
  rw [ha.2.2.1] at hlt
  exact hlt

theorem psi_cons (n : Nat) (s : Notes) (x : Nat × Int) (rest : Todo) :
    psi n s (x :: rest) = psi n s rest + 1 := by
  unfold psi
  rw [List.length_cons]
  omega

theorem psi_setNet {n : Nat} {s : Notes} {e : Nat} {v : Int} {rest : Todo}
    (hn : s.net e = none) (he : e < n) :
    psi n (setNet s e v) (settle s e v ++ rest) + 2 = psi n s ((e, v) :: rest) := by
  have hsum : sumTo n (fun i => if ((setNet s e v).net i).isNone
        then 1 + ((setNet s e v).enterParents i).length else 0)
      + (if (s.net e).isNone then 1 + (s.enterParents e).length else 0)
      = sumTo n (fun i => if (s.net i).isNone then 1 + (s.enterParents i).length else 0)
      + (if ((setNet s e v).net e).isNone
          then 1 + ((setNet s e v).enterParents e).length else 0) :=
    sumTo_update n he (fun i hi => by
      show (if (put s.net e (some v) i).isNone then 1 + (s.enterParents i).length else 0) = _
      rw [put_other _ _ hi])
  have h1 : (if (s.net e).isNone then 1 + (s.enterParents e).length else 0)
      = 1 + (s.enterParents e).length := by
    rw [hn]
    rfl
  have h2 : (if ((setNet s e v).net e).isNone
      then 1 + ((setNet s e v).enterParents e).length else 0) = 0 := by
    rw [setNet_net, put_same]
    rfl
  have h3 : (settle s e v ++ rest).length = (s.enterParents e).length + rest.length := by
    simp [settle]
  unfold psi
  rw [h3, List.length_cons]
  omega

theorem cinv_drop_todo {s : Notes} {e : Nat} {v : Int} {rest : Todo} {X : List Item}
    (hc : CInv code s ((e, v) :: rest) X) : CInv code s rest X :=
  { hc with todo := fun e' v' h => hc.todo e' v' (List.mem_cons_of_mem _ h) }

theorem cinv_setNet (hv : Valid code limit) {s : Notes} {e : Nat} {v : Int} {rest : Todo}
    {X : List Item} (hc : CInv code s ((e, v) :: rest) X) (_hn : s.net e = none) :
    CInv code (setNet s e v) (settle s e v ++ rest) X := by
  obtain ⟨hent, hret⟩ := hc.todo e v (List.mem_cons.mpr (Or.inl rfl))
  exact
    { items := fun it h => by
        rcases List.mem_append.mp h with h | h
        · exact hc.items it (List.mem_append_left _ h)
        · rw [setNet_work] at h
          rcases List.mem_append.mp h with h | h
          · obtain ⟨p, hp, hit⟩ := List.mem_map.mp (List.mem_reverse.mp h)
            obtain ⟨pc, o, h1, h2, h3, h4, h5, h6⟩ := hc.pend e p.1 p.2.1 p.2.2 hp
            rw [← hit]
            refine ⟨h5, ?_⟩
            show ReachPre code p.2.2 p.1 (p.2.1 + v)
            rw [h1, h2]
            exact reach_return hv h6 h3 h4 hret
          · exact hc.items it (List.mem_append_right _ h)
      marks := hc.marks
      nets := fun e' v' h => by
        rw [setNet_net] at h
        by_cases hee : e' = e
        · rw [hee, put_same] at h
          have hvv : v = v' := Option.some.inj h
          rw [hee, ← hvv]
          exact ⟨hent, hret⟩
        · rw [put_other _ _ hee] at h
          exact hc.nets e' v' h
      todo := fun e' v' h => by
        rcases List.mem_append.mp h with h | h
        · obtain ⟨p, hp, hpe⟩ := List.mem_map.mp (List.mem_reverse.mp h)
          obtain ⟨hl, hep⟩ := hc.enterP e p.1 p.2 hp
          have h1 : p.1 = e' := congrArg Prod.fst hpe
          have h2 : p.2 + v = v' := congrArg Prod.snd hpe
          rw [← h1, ← h2]
          exact ⟨hep, retW_link hl hret⟩
        · exact hc.todo e' v' (List.mem_cons_of_mem _ h)
      req1 := hc.req1
      req2 := hc.req2
      pend := fun d r oc c h => by
        rw [setNet_pending] at h
        by_cases hde : d = e
        · rw [hde, put_same] at h
          cases h
        · rw [put_other _ _ hde] at h
          exact hc.pend d r oc c h
      parents := hc.parents
      enterP := hc.enterP
      jc := hc.jc
      returning := hc.returning
      dem := hc.dem }

/-- In valid code, settling nets never finds a conflict, and its
budget is enough. -/
theorem resolve_complete (hv : Valid code limit) {X : List Item} :
    ∀ (fuel : Nat) (s : Notes) (T : Todo), psi code.size s T ≤ fuel → CInv code s T X →
    ∃ s', resolve fuel s T = some s' ∧ CInv code s' [] X
  | _, s, [], _, hc => ⟨s, by simp [resolve], hc⟩
  | 0, s, (e, v) :: rest, hf, _ => by
    rw [psi_cons] at hf
    omega
  | fuel + 1, s, (e, v) :: rest, hf, hc => by
    obtain ⟨hent, hret⟩ := hc.todo e v (List.mem_cons.mpr (Or.inl rfl))
    have helt := ent_lt hv hent
    simp only [resolve]
    cases hn : s.net e with
    | some w =>
      have hwv : w = v := retW_unique hv hent (hc.nets e w hn).2 hret
      simp only [hwv, ↓reduceIte]
      exact resolve_complete hv fuel s rest (by rw [psi_cons] at hf; omega) (cinv_drop_todo hc)
    | none =>
      show ∃ s', resolve fuel (setNet s e v) (settle s e v ++ rest) = some s' ∧ _
      exact resolve_complete hv fuel _ _
        (by have := psi_setNet (v := v) (rest := rest) hn helt; omega) (cinv_setNet hv hc hn)

end Ref
end EIP8337
