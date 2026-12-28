# EIP-8337 in Lean

The constraints of EIP-8337 and its reference algorithm, written in
Lean 4, with a proof that the algorithm accepts a code if and only if
the code meets the constraints.

```lean
theorem sound        : validate code limit = true → Valid code limit
theorem complete     : Valid code limit → validate code limit = true
theorem validate_iff : validate code limit = true ↔ Valid code limit
```

`Valid` is the five constraints ([`EIP8337/Spec.lean`](EIP8337/Spec.lean)).  `validate` is
the reference algorithm ([`EIP8337/Algorithm.lean`](EIP8337/Algorithm.lean), where it is
`Ref.validate`).  The theorems are in [`EIP8337/Main.lean`](EIP8337/Main.lean).  `limit` is the
limit on a demand, 1024.

[`CONSTRAINTS.md`](CONSTRAINTS.md) sets each constraint beside the EIP's words and reads
the Lean aloud.  It is the page to read first.  [`ALGORITHM.md`](ALGORITHM.md) sets
[`validator.py`](../validator.py) beside the Lean algorithm, part by part.

## Checking it

Install Lean with `elan`.  The file `lean-toolchain` names the
version, 4.36.0, and there are no other dependencies.  Then:

```sh
lake build
```

The build takes about a minute.  It checks every proof and runs every
test, and it fails if a proof has a hole or a test does not pass.
Among its output are three lines:

```text
'EIP8337.sound' depends on axioms: [propext, Classical.choice, Quot.sound]
'EIP8337.complete' depends on axioms: [propext, Classical.choice, Quot.sound]
'EIP8337.validate_iff' depends on axioms: [propext, Classical.choice, Quot.sound]
```

Those are Lean's three standard axioms.  A proof with a hole in it
would list `sorryAx` among them.

## What is proven, and what is not

Proven: the Lean algorithm accepts exactly the codes that meet the
Lean statement of the constraints.

Not proven, and so resting on tests and on reading:

* **That the Lean statement of the constraints says what the EIP
  says.**  [`Spec.lean`](EIP8337/Spec.lean) is written to be read beside the EIP: each
  definition has the EIP's name for the term and stands under the EIP's
  words for it.
* **That the Lean algorithm is the algorithm of [`validator.py`](../validator.py).**  It
  is a transcription, branch for branch, set out in [`ALGORITHM.md`](ALGORITHM.md).  [`Tests.lean`](EIP8337/Tests.lean) requires it to
  give the Python's verdict on the shared test vectors, which are the
  EIP's own tables, and on twenty thousand random programs.
* **That every execution of the EVM follows a path.**  [`Spec.lean`](EIP8337/Spec.lean)
  states the constraints over *paths*, as the EIP does: a position, a
  depth of the data stack and a return stack, going on by four rules of
  control flow.  An execution takes one arm of each `JUMPI`, and each
  instruction changes the depth as the opcode table says, so it is one
  of the paths.  There is no EVM in these files for that to be proven
  of.
* **EIP-8024's immediates.**  The opcode table is the reference's:
  through Prague, with EIP-7979's three instructions.

The Lean algorithm is the Python branch for branch.  It differs in
how it keeps its notes (tables, where the Python has dictionaries), in
giving each loop a budget of steps (`complete` shows that no budget
runs out on valid code), and in the order in which the demand checking
takes the entries, on which the result does not depend.  [`ALGORITHM.md`](ALGORITHM.md)
lists the differences in full.

Where the Lean and the EIP differ, the EIP governs.

## The files

| File | What it holds |
|---|---|
| [`Opcodes`](EIP8337/Opcodes.lean), [`Basic`](EIP8337/Basic.lean) | the opcode table; code, instructions, destinations |
| [`Spec`](EIP8337/Spec.lean) | the EIP's definitions and its five constraints: `Valid` |
| [`Algorithm`](EIP8337/Algorithm.lean) | the reference algorithm: `Ref.validate` |
| [`Main`](EIP8337/Main.lean) | the three theorems |
| [`Ann`](EIP8337/Ann.lean) | the same definitions over paths that carry notes, which is the form the proofs work with |
| [`BridgeSim`](EIP8337/BridgeSim.lean), [`BridgeNotes`](EIP8337/BridgeNotes.lean), [`BridgeLift`](EIP8337/BridgeLift.lean) | the two forms of `Valid` are the same |
| [`Record`](EIP8337/Record.lean), [`RecordValid`](EIP8337/RecordValid.lean) | a record of a code, the conditions that make it good, and the proof that a code with a good record is valid |
| [`Terms`](EIP8337/Terms.lean), [`Scan`](EIP8337/Scan.lean), [`Paths`](EIP8337/Paths.lean) | facts about entries, the scan for instructions, and paths |
| [`SoundInv`](EIP8337/SoundInv.lean) … [`SoundEnd`](EIP8337/SoundEnd.lean), [`Sound`](EIP8337/Sound.lean) | the algorithm ends with a good record |
| [`Witness`](EIP8337/Witness.lean), [`Measures`](EIP8337/Measures.lean) | what the algorithm's notes stand for, in paths; how much it has left to do |
| [`CompleteResolve`](EIP8337/CompleteResolve.lean) … [`CompleteRun`](EIP8337/CompleteRun.lean), [`Complete`](EIP8337/Complete.lean) | on valid code the algorithm has no cause to reject, and no budget runs out |
| [`Vectors`](EIP8337/Vectors.lean), [`Tests`](EIP8337/Tests.lean) | the shared test vectors, and the Python's verdicts on random programs |

Only `Opcodes`, `Basic`, `Spec`, `Algorithm` and `Main` state anything.
The rest is proof, which Lean checks, and tests.
