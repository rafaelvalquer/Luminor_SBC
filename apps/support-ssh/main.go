// support-ssh issues and verifies a single SSH support conversation.
package main

import (
	"bufio"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/pem"
	"fmt"
	"io"
	"math/big"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const challengeLifetime = 90 * time.Second
const credentialLifetime = 7 * 24 * time.Hour
const config = "/etc/luminor/support-ssh"

var wire = base64.RawURLEncoding.Strict()

func readTrustFile(path string) ([]byte, error) {
	const maxFileSize = 64 << 10
	info, err := os.Lstat(path)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() || info.Mode().Perm()&0022 != 0 || info.Size() > maxFileSize {
		return nil, fmt.Errorf("arquivo de confiança inválido")
	}
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, maxFileSize+1))
	if len(data) > maxFileSize {
		return nil, fmt.Errorf("arquivo de confiança excede o limite")
	}
	return data, err
}

func hostID(path string) (string, error) {
	data, err := readTrustFile(path)
	if err != nil {
		return "", err
	}
	fields := strings.Fields(string(data))
	if len(fields) < 2 || fields[0] != "ssh-ed25519" {
		return "", fmt.Errorf("chave pública de host Ed25519 ausente")
	}
	key, err := base64.StdEncoding.DecodeString(fields[1])
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(key)
	return hex.EncodeToString(digest[:]), nil
}

func issue(host string, now time.Time) (string, error) {
	nonce := make([]byte, 32)
	if _, err := rand.Read(nonce); err != nil {
		return "", err
	}
	return fmt.Sprintf("LSC1.%s.%d.%s", host, now.Unix(), wire.EncodeToString(nonce)), nil
}

func verify(challenge, response, host string, roots *x509.CertPool, revoked string, now time.Time) (string, error) {
	fields := strings.Split(challenge, ".")
	if len(fields) != 4 || fields[0] != "LSC1" || fields[1] != host {
		return "", fmt.Errorf("desafio incorreto")
	}
	issued, err := strconv.ParseInt(fields[2], 10, 64)
	if err != nil || issued > now.Unix() || issued <= now.Add(-challengeLifetime).Unix() {
		return "", fmt.Errorf("desafio expirado")
	}
	nonce, err := wire.DecodeString(fields[3])
	if err != nil || len(nonce) != 32 {
		return "", fmt.Errorf("nonce inválido")
	}
	fields = strings.Split(response, ".")
	if len(response) > 1023 || len(fields) != 3 || fields[0] != "LSR1" {
		return "", fmt.Errorf("resposta inválida")
	}
	der, err := wire.DecodeString(fields[1])
	if err != nil || len(der) > 690 {
		return "", fmt.Errorf("credencial inválida")
	}
	cert, err := verifyCredential(der, roots, now)
	if err != nil {
		return "", err
	}
	fingerprint := sha256.Sum256(cert.Raw)
	identity := hex.EncodeToString(fingerprint[:])
	for _, entry := range strings.Fields(revoked) {
		if strings.EqualFold(entry, identity) {
			return "", fmt.Errorf("credencial revogada")
		}
		if _, err := hex.DecodeString(entry); err != nil || len(entry) != 64 {
			return "", fmt.Errorf("lista de revogação inválida")
		}
	}
	key, ok := cert.PublicKey.(*ecdsa.PublicKey)
	sig, err := wire.DecodeString(fields[2])
	digest := sha256.Sum256([]byte(challenge))
	if !ok || key.Curve != elliptic.P256() || err != nil || len(sig) != 64 || !ecdsa.Verify(key, digest[:], new(big.Int).SetBytes(sig[:32]), new(big.Int).SetBytes(sig[32:])) {
		return "", fmt.Errorf("assinatura inválida")
	}
	return identity, nil
}

func verifyCredential(der []byte, roots *x509.CertPool, now time.Time) (*x509.Certificate, error) {
	if len(der) > 690 {
		return nil, fmt.Errorf("credencial longa demais")
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil || cert.IsCA || cert.KeyUsage&x509.KeyUsageDigitalSignature == 0 ||
		cert.NotAfter.Sub(cert.NotBefore) > credentialLifetime {
		return nil, fmt.Errorf("credencial inválida")
	}
	clientAuth := false
	for _, usage := range cert.ExtKeyUsage {
		clientAuth = clientAuth || usage == x509.ExtKeyUsageClientAuth
	}
	if !clientAuth {
		return nil, fmt.Errorf("finalidade da credencial inválida")
	}
	if _, err := cert.Verify(x509.VerifyOptions{
		Roots: roots, CurrentTime: now, KeyUsages: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth},
	}); err != nil {
		return nil, err
	}
	key, ok := cert.PublicKey.(*ecdsa.PublicKey)
	if !ok || key.Curve != elliptic.P256() {
		return nil, fmt.Errorf("credencial precisa de chave ECDSA P-256")
	}
	return cert, nil
}

func loadAuthority(path string) (*x509.CertPool, error) {
	ca, err := readTrustFile(path)
	if err != nil {
		return nil, err
	}
	block, rest := pem.Decode(ca)
	if block == nil || block.Type != "CERTIFICATE" || strings.TrimSpace(string(rest)) != "" {
		return nil, fmt.Errorf("autoridade inválida")
	}
	authority, err := x509.ParseCertificate(block.Bytes)
	if err != nil || !authority.IsCA || authority.KeyUsage&x509.KeyUsageCertSign == 0 {
		return nil, fmt.Errorf("autoridade inválida")
	}
	roots := x509.NewCertPool()
	roots.AddCert(authority)
	return roots, nil
}

func checkCredential(caPath, leafPath string) error {
	roots, err := loadAuthority(caPath)
	if err != nil {
		return err
	}
	data, err := readTrustFile(leafPath)
	if err != nil {
		return err
	}
	if block, rest := pem.Decode(data); block != nil && block.Type == "CERTIFICATE" && strings.TrimSpace(string(rest)) == "" {
		data = block.Bytes
	}
	cert, err := verifyCredential(data, roots, time.Now())
	if err != nil {
		return err
	}
	fmt.Printf("%x\n", sha256.Sum256(cert.Raw))
	return nil
}

func run(mode string) error {
	host, err := hostID("/etc/ssh/ssh_host_ed25519_key.pub")
	if err != nil {
		return err
	}
	switch mode {
	case "challenge":
		value, err := issue(host, time.Now())
		if err == nil {
			fmt.Println(value)
		}
		return err
	case "verify":
		roots, err := loadAuthority(filepath.Join(config, "authority.pem"))
		if err != nil {
			return err
		}
		revoked, err := readTrustFile(filepath.Join(config, "revoked"))
		if err != nil {
			return err
		}
		input := bufio.NewScanner(os.Stdin)
		input.Buffer(make([]byte, 4096), 1024)
		if !input.Scan() {
			return fmt.Errorf("desafio ausente")
		}
		challenge := input.Text()
		if !input.Scan() {
			return fmt.Errorf("resposta ausente")
		}
		identity, err := verify(challenge, input.Text(), host, roots, string(revoked), time.Now())
		if err == nil {
			fmt.Println(identity)
		}
		return err
	default:
		return fmt.Errorf("modo inválido")
	}
}

func main() {
	if len(os.Args) == 4 && os.Args[1] == "check-credential" {
		if err := checkCredential(os.Args[2], os.Args[3]); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		return
	}
	if len(os.Args) != 2 || run(os.Args[1]) != nil {
		os.Exit(1)
	}
}
