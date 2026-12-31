package main

import (
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestConsoleNegotiatesHTTP2AfterLoopbackStarts(t *testing.T) {
	handler := http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = io.WriteString(w, "console")
	})
	fixture := httptest.NewTLSServer(handler)
	defer fixture.Close()

	plain, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer plain.Close()
	encrypted, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer encrypted.Close()

	server := newConsoleHTTPServer(handler)
	server.TLSConfig.Certificates = fixture.TLS.Certificates
	defer server.Close()
	go server.Serve(plain)
	plainClient := &http.Client{Timeout: 5 * time.Second}
	plainResponse, err := plainClient.Get("http://" + plain.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	plainResponse.Body.Close()
	if plainResponse.StatusCode != http.StatusOK || plainResponse.ProtoMajor != 1 {
		t.Fatalf("loopback: protocolo %s, status %d", plainResponse.Proto, plainResponse.StatusCode)
	}

	go server.ServeTLS(encrypted, "", "")
	transport := fixture.Client().Transport.(*http.Transport).Clone()
	transport.ForceAttemptHTTP2 = true
	defer transport.CloseIdleConnections()
	tlsClient := &http.Client{Transport: transport, Timeout: 5 * time.Second}
	encryptedResponse, err := tlsClient.Get("https://" + encrypted.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer encryptedResponse.Body.Close()
	body, err := io.ReadAll(encryptedResponse.Body)
	if err != nil || encryptedResponse.ProtoMajor != 2 || encryptedResponse.StatusCode != http.StatusOK || string(body) != "console" {
		t.Fatalf("gestão TLS: protocolo %s, status %d, corpo %q, erro %v", encryptedResponse.Proto, encryptedResponse.StatusCode, body, err)
	}
}
