package main

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

func TestRoutingMessageFile(t *testing.T) {
	dir := t.TempDir()
	const original = "INVITE sip:7000@sbc.test SIP/2.0\r\nX-Fixture: síntese\r\n\r\n"
	filename := filepath.Join(dir, "valid.sip")
	if err := os.WriteFile(filename, []byte(original), 0600); err != nil {
		t.Fatal(err)
	}
	if message, err := readRoutingMessage(filename); err != nil || message != original {
		t.Fatalf("leitura alterou os bytes: %q (%v)", message, err)
	}
	for _, tc := range []struct {
		name string
		data string
	}{
		{"vazio", ""},
		{"NUL", original + "\x00"},
		{"UTF8 inválido", original + "\xff"},
		{"acima do limite", strings.Repeat("a", configuration.MaxSIPPreviewBytes+1)},
	} {
		t.Run(tc.name, func(t *testing.T) {
			path := filepath.Join(dir, "private-path")
			if err := os.WriteFile(path, []byte(tc.data), 0600); err != nil {
				t.Fatal(err)
			}
			if data, err := readRoutingMessage(path); err == nil || data != "" || strings.Contains(err.Error(), path) {
				t.Fatalf("arquivo inválido aceito ou divulgado: %v", err)
			}
		})
	}
	if _, err := readRoutingMessage(dir); err == nil {
		t.Fatal("diretório aceito como mensagem")
	}
	if runtime.GOOS == "linux" {
		link := filepath.Join(dir, "link.sip")
		if err := os.Symlink(filename, link); err != nil {
			t.Fatal(err)
		}
		if _, err := readRoutingMessage(link); err == nil {
			t.Fatal("link simbólico aceito")
		}
	}
}
