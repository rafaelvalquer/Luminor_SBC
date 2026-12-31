package main

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/hex"
	"math/big"
	"strings"
	"testing"
	"time"
)

func keyForTest(t *testing.T) *ecdsa.PrivateKey {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	return key
}

func issueForTest(t *testing.T, subject, issuer *x509.Certificate, key *ecdsa.PublicKey, signer *ecdsa.PrivateKey) *x509.Certificate {
	t.Helper()
	der, err := x509.CreateCertificate(rand.Reader, subject, issuer, key, signer)
	if err != nil {
		t.Fatal(err)
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil {
		t.Fatal(err)
	}
	return cert
}

func TestSupportConversation(t *testing.T) {
	now := time.Unix(1798720000, 0)
	caKey, techKey := keyForTest(t), keyForTest(t)
	caTemplate := &x509.Certificate{
		SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "Luminor test CA"},
		NotBefore: now.Add(-time.Hour), NotAfter: now.Add(30 * 24 * time.Hour),
		IsCA: true, BasicConstraintsValid: true, KeyUsage: x509.KeyUsageCertSign,
	}
	ca := issueForTest(t, caTemplate, caTemplate, &caKey.PublicKey, caKey)
	roots := x509.NewCertPool()
	roots.AddCert(ca)
	leaf := issueForTest(t, &x509.Certificate{
		SerialNumber: big.NewInt(2), Subject: pkix.Name{CommonName: "Técnico de teste"},
		NotBefore: now.Add(-time.Hour), NotAfter: now.Add(time.Hour),
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth},
	}, ca, &techKey.PublicKey, caKey)
	host := strings.Repeat("a", 64)
	challenge, err := issue(host, now)
	if err != nil {
		t.Fatal(err)
	}
	newChallenge, err := issue(host, now)
	if err != nil || newChallenge == challenge {
		t.Fatal("nova conversa precisa de outro desafio")
	}
	digest := sha256.Sum256([]byte(challenge))
	r, s, err := ecdsa.Sign(rand.Reader, techKey, digest[:])
	if err != nil {
		t.Fatal(err)
	}
	signature := make([]byte, 64)
	r.FillBytes(signature[:32])
	s.FillBytes(signature[32:])
	response := "LSR1." + wire.EncodeToString(leaf.Raw) + "." + wire.EncodeToString(signature)
	if len(response) > 1023 {
		t.Fatal("contrachave excede o limite do cliente SSH")
	}
	fingerprint := sha256.Sum256(leaf.Raw)
	identity := hex.EncodeToString(fingerprint[:])
	if got, err := verify(challenge, response, host, roots, "", now); err != nil || got != identity {
		t.Fatalf("identidade=%q, erro=%v", got, err)
	}
	for _, tc := range []struct {
		name, challenge, host, revoked string
		roots                          *x509.CertPool
		now                            time.Time
	}{
		{"outra sessão", newChallenge, host, "", roots, now},
		{"outro host", challenge, strings.Repeat("b", 64), "", roots, now},
		{"revogada", challenge, host, identity, roots, now},
		{"lista inválida", challenge, host, "inválida", roots, now},
		{"prazo", challenge, host, "", roots, now.Add(challengeLifetime)},
		{"emissão futura", challenge, host, "", roots, now.Add(-time.Second)},
		{"CA não confiável", challenge, host, "", x509.NewCertPool(), now},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := verify(tc.challenge, response, tc.host, tc.roots, tc.revoked, tc.now); err == nil {
				t.Fatal("resposta aceita")
			}
		})
	}
}
