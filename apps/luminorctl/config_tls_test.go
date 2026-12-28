package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/x509"
	"encoding/pem"
	"fmt"
	"math/big"
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"
)

func TestConfiguredCertificatePeriod(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("o compilador gera caminhos PEM absolutos de Linux")
	}
	path := filepath.Join(t.TempDir(), "server.pem")
	now := time.Now().UTC().Truncate(time.Second)
	public, key, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	cert := &x509.Certificate{SerialNumber: big.NewInt(1), NotBefore: now.Add(-time.Hour), NotAfter: now.Add(time.Hour)}
	raw, err := x509.CreateCertificate(rand.Reader, cert, cert, public, key)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: raw}), 0600); err != nil {
		t.Fatal(err)
	}
	artifact := []byte(fmt.Sprintf(`socket=tls:192.168.56.20:5061
modparam("tls_mgm", "server_domain", "p1_ingress")
modparam("tls_mgm", "certificate", "[p1_ingress]%s")
modparam("tls_mgm", "certificate", "[p1_egress]/unavailable.pem")
`, path))
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	for _, tc := range []struct {
		name string
		ctx  context.Context
		now  time.Time
		want string
	}{
		{"within period", context.Background(), now, "PASS"},
		{"before period", context.Background(), cert.NotBefore.Add(-time.Second), "FAIL"},
		{"after period", context.Background(), cert.NotAfter.Add(time.Second), "FAIL"},
		{"canceled", ctx, now, "UNKNOWN"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			result, _, _ := assessConfiguredCertificates(tc.ctx, artifact, tc.now)
			if result != tc.want {
				t.Fatalf("diagnosis=%s, want %s", result, tc.want)
			}
		})
	}
}
