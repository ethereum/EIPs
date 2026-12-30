import Crypto
import Lean.Data.Json
import SigHash.Model

/-!
# Model as a program

Reads a JSON list of transactions, for `tests.py --lean`.
Prints a line for each: its `compute_sig_hash_40` in hex, or `none`.
-/

open Lean SigHash

instance : FromJson UInt8 where
  fromJson? json := do
    let n ← json.getNat?
    if n < 256 then return n.toUInt8 else throw s!"{n} is not a byte"

deriving instance FromJson for FrameGasAmounts, Frame, FrameTxFees, FrameTx

/-- `shake_256(data).digest(BYTES_PER_CHUNK)` -/
def shake256_320 (data : Bytes) : Bytes :=
  (Crypto.Hash.xof .shake256 BYTES_PER_CHUNK data.toByteArray).toByteArray.toList

def main : IO Unit := do
  let input ← (← IO.getStdin).readToEnd
  let txs : List FrameTx ← IO.ofExcept (Json.parse input >>= fromJson?)
  for tx in txs do
    match compute_sig_hash_40 shake256_320 tx with
    | some sig_hash => IO.println (Crypto.Hex.encode sig_hash.toByteArray)
    | none => IO.println "none"
