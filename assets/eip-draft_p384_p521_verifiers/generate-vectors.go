// Generates the P-384 and P-521 verifier test vectors. Keys are derived from
// the curve name, and each signature is the RFC 6979 deterministic ECDSA
// signature of the message's SHA-384 or SHA-512 digest, normalized to low-s.
package main

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/hmac"
	"crypto/sha512"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"hash"
	"math/big"
	"os"
)

type curve struct {
	Name    string
	Address string
	Gas     uint64
	Curve   elliptic.Curve
	W       int // byte width of coordinates and signature components
	Hash    func() hash.Hash
}

var curves = []curve{
	{"P-384", "0x81a6", 63100, elliptic.P384(), 48, sha512.New384},
	{"P-521", "0x81a7", 260600, elliptic.P521(), 66, sha512.New},
}

type vector struct {
	Curve     string `json:"curve"`
	Verifier  string `json:"verifier"`
	Gas       uint64 `json:"gas"`
	PublicKey string `json:"publicKey"`
	Key       string `json:"key"`
	Msg       string `json:"msg"`
	Proof     string `json:"proof"`
	Valid     bool   `json:"valid"`
	Reason    string `json:"reason,omitempty"`
}

func hx(b []byte) string { return "0x" + hex.EncodeToString(b) }

func digest(c curve, data []byte) []byte {
	h := c.Hash()
	h.Write(data)
	return h.Sum(nil)
}

// bits2int of RFC 6979 Section 2.3.2: the leftmost qlen bits of b as an integer.
func bits2int(b []byte, qlen int) *big.Int {
	x := new(big.Int).SetBytes(b)
	if excess := len(b)*8 - qlen; excess > 0 {
		x.Rsh(x, uint(excess))
	}
	return x
}

// nonce is the deterministic k of RFC 6979 Section 3.2 for the private key d
// and the message digest h1, with HMAC over the curve's hash.
func nonce(c curve, d *big.Int, h1 []byte) *big.Int {
	n := c.Curve.Params().N
	qlen := n.BitLen()
	rlen := (qlen + 7) / 8
	int2octets := func(x *big.Int) []byte { return x.FillBytes(make([]byte, rlen)) }
	bits2octets := func(b []byte) []byte { return int2octets(new(big.Int).Mod(bits2int(b, qlen), n)) }
	mac := func(k []byte, parts ...[]byte) []byte {
		m := hmac.New(c.Hash, k)
		for _, p := range parts {
			m.Write(p)
		}
		return m.Sum(nil)
	}
	hlen := c.Hash().Size()
	v := make([]byte, hlen)
	for i := range v {
		v[i] = 0x01
	}
	k := make([]byte, hlen)
	k = mac(k, v, []byte{0x00}, int2octets(d), bits2octets(h1))
	v = mac(k, v)
	k = mac(k, v, []byte{0x01}, int2octets(d), bits2octets(h1))
	v = mac(k, v)
	for {
		var t []byte
		for len(t) < rlen {
			v = mac(k, v)
			t = append(t, v...)
		}
		if x := bits2int(t[:rlen], qlen); x.Sign() > 0 && x.Cmp(n) < 0 {
			return x
		}
		k = mac(k, v, []byte{0x00})
		v = mac(k, v)
	}
}

// sign is ECDSA signature generation, FIPS 186-5 Section 6.4.1, with the RFC
// 6979 nonce, returning the low-s form.
func sign(c curve, d *big.Int, h1 []byte) (r, s *big.Int) {
	n := c.Curve.Params().N
	e := bits2int(h1, n.BitLen())
	for {
		k := nonce(c, d, h1)
		x, _ := c.Curve.ScalarBaseMult(k.Bytes())
		r = new(big.Int).Mod(x, n)
		if r.Sign() == 0 {
			panic("r = 0")
		}
		s = new(big.Int).Mul(r, d)
		s.Add(s, e)
		s.Mul(s, new(big.Int).ModInverse(k, n))
		s.Mod(s, n)
		if s.Sign() == 0 {
			panic("s = 0")
		}
		if s.Cmp(new(big.Int).Rsh(n, 1)) > 0 {
			s.Sub(n, s)
		}
		return r, s
	}
}

func main() {
	var out []vector
	for _, c := range curves {
		n := c.Curve.Params().N
		w := c.W
		pad := func(x *big.Int) []byte { return x.FillBytes(make([]byte, w)) }

		// Deterministic private key: SHA-512 of the curve name, reduced into [1, n-1].
		seed := sha512.Sum512([]byte("p384-p521 verifier vectors: " + c.Name))
		d := new(big.Int).SetBytes(seed[:])
		d.Mod(d, new(big.Int).Sub(n, big.NewInt(1)))
		d.Add(d, big.NewInt(1))
		qx, qy := c.Curve.ScalarBaseMult(d.Bytes())
		pub := &ecdsa.PublicKey{Curve: c.Curve, X: qx, Y: qy}
		pk := append(pad(qx), pad(qy)...)
		key := digest(c, pk)

		msg40 := sha512.Sum512([]byte("EIP-8141 proof frame: " + c.Name + " test vector"))
		msg32 := sha512.Sum512([]byte("EIP-8141 proof frame: " + c.Name + " 32-byte message"))

		add := func(msg []byte, key, proof []byte, valid bool, reason string) {
			out = append(out, vector{c.Name, c.Address, c.Gas, hx(proof[:2*w]), hx(key), hx(msg), hx(proof), valid, reason})
		}
		proofFor := func(msg []byte) ([]byte, *big.Int, *big.Int) {
			h1 := digest(c, msg)
			r, s := sign(c, d, h1)
			if !ecdsa.Verify(pub, h1, r, s) {
				panic("signature does not verify")
			}
			return append(append(append(pad(qx), pad(qy)...), pad(r)...), pad(s)...), r, s
		}

		proof40, r, s := proofFor(msg40[:40])
		add(msg40[:40], key, proof40, true, "")
		proof32, _, _ := proofFor(msg32[:32])
		add(msg32[:32], key, proof32, true, "")

		// The same signature with s replaced by n - s: valid ECDSA, but not low-s.
		high := append(append(append(pad(qx), pad(qy)...), pad(r)...), pad(new(big.Int).Sub(n, s))...)
		add(msg40[:40], key, high, false, "high-s")

		// The signature of the 32-byte message presented for the same bytes padded to 40.
		padded := append(append([]byte{}, msg32[:32]...), make([]byte, 8)...)
		add(padded, key, proof32, false, "message length")

		// The key of a public key that is not on the curve, with its proof.
		badY := new(big.Int).Add(qy, big.NewInt(1))
		badPk := append(pad(qx), pad(badY)...)
		badProof := append(append([]byte{}, badPk...), proof40[2*w:]...)
		add(msg40[:40], digest(c, badPk), badProof, false, "point not on curve")
	}
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", "  ")
	if err := enc.Encode(out); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
