// Generates the SLH-DSA verifier test vectors: one valid proof per FIPS 205
// parameter set, with keys derived from the parameter set name and the
// deterministic signature of the message with the empty context string.
package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"

	"github.com/cloudflare/circl/sign/slhdsa"
	"golang.org/x/crypto/sha3"
)

type set struct {
	Name    string
	Address string
	Gas     uint64
}

var sets = []set{
	{"SLH-DSA-SHA2-128s", "0x81a4", 93500},
	{"SLH-DSA-SHAKE-128s", "0x81a5", 98400},
	{"SLH-DSA-SHA2-128f", "0x81a6", 282100},
	{"SLH-DSA-SHAKE-128f", "0x81a7", 296700},
	{"SLH-DSA-SHA2-192s", "0x81a8", 144700},
	{"SLH-DSA-SHAKE-192s", "0x81a9", 144000},
	{"SLH-DSA-SHA2-192f", "0x81aa", 423800},
	{"SLH-DSA-SHAKE-192f", "0x81ab", 435900},
	{"SLH-DSA-SHA2-256s", "0x81ac", 216000},
	{"SLH-DSA-SHAKE-256s", "0x81ad", 215700},
	{"SLH-DSA-SHA2-256f", "0x81ae", 438700},
	{"SLH-DSA-SHAKE-256f", "0x81af", 447500},
}

type vector struct {
	ParameterSet string `json:"parameterSet"`
	Verifier     string `json:"verifier"`
	Gas          uint64 `json:"gas"`
	PublicKey    string `json:"publicKey"`
	Key          string `json:"key"`
	Msg          string `json:"msg"`
	Proof        string `json:"proof"`
	Valid        bool   `json:"valid"`
}

func keccak(b []byte) []byte {
	h := sha3.NewLegacyKeccak256()
	h.Write(b)
	return h.Sum(nil)
}

func hx(b []byte) string { return "0x" + hex.EncodeToString(b) }

func main() {
	msg := keccak([]byte("EIP-8141 proof frame: SLH-DSA test vector"))
	var out []vector
	for _, s := range sets {
		id, err := slhdsa.IDByName(s.Name)
		if err != nil {
			panic(err)
		}
		// Deterministic key material: SHAKE256 of the parameter set name.
		rnd := sha3.NewShake256()
		rnd.Write([]byte("slh-dsa verifier vectors: " + s.Name))
		pub, priv, err := slhdsa.GenerateKey(rnd, id)
		if err != nil {
			panic(err)
		}
		pk, err := pub.MarshalBinary()
		if err != nil {
			panic(err)
		}
		sig, err := slhdsa.SignDeterministic(&priv, slhdsa.NewMessage(msg), nil)
		if err != nil {
			panic(err)
		}
		if !slhdsa.Verify(&pub, slhdsa.NewMessage(msg), sig, nil) {
			panic("self-verify failed for " + s.Name)
		}
		// Sanity: tampering must fail.
		bad := append([]byte{}, sig...)
		bad[len(bad)-1] ^= 1
		if slhdsa.Verify(&pub, slhdsa.NewMessage(msg), bad, nil) {
			panic("tampered signature verified for " + s.Name)
		}
		proof := append(append([]byte{}, pk...), sig...)
		out = append(out, vector{
			ParameterSet: s.Name, Verifier: s.Address, Gas: s.Gas,
			PublicKey: hx(pk), Key: hx(keccak(pk)), Msg: hx(msg), Proof: hx(proof), Valid: true,
		})
		fmt.Fprintf(os.Stderr, "%-20s pk=%d sig=%d proof=%d\n", s.Name, len(pk), len(sig), len(proof))
	}
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", "  ")
	if err := enc.Encode(out); err != nil {
		panic(err)
	}
}
