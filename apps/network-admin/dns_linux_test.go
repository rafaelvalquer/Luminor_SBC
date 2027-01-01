package main

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/networkconfig"
)

func testResolver(t *testing.T) dnsSystem {
	t.Helper()
	dir := t.TempDir()
	dns := dnsSystem{
		path:      filepath.Join(dir, "etc-resolv.conf"),
		nssPath:   filepath.Join(dir, "nsswitch.conf"),
		directory: filepath.Join(dir, "resolver"),
		owner:     uint32(os.Geteuid()),
	}
	if err := os.Mkdir(dns.directory, 0755); err != nil {
		t.Fatal(err)
	}
	writeResolverFixture(t, dns.nssPath, "hosts: files dns\n")
	writeResolverFixture(t, filepath.Join(dns.directory, automaticResolver), "nameserver 10.0.0.2\nsearch lab.internal\noptions timeout:1 rotate\n")
	if err := os.Symlink(filepath.Join(dns.directory, currentResolver), dns.path); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(automaticResolver, filepath.Join(dns.directory, currentResolver)); err != nil {
		t.Fatal(err)
	}
	return dns
}

func writeResolverFixture(t *testing.T, name, content string) {
	t.Helper()
	if err := os.WriteFile(name, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}
}

func expectDNS(t *testing.T, dns dnsSystem, servers ...string) {
	t.Helper()
	state := dns.status(true)
	if !state.Writable || !slices.Equal(state.Servers, servers) {
		t.Fatalf("estado de DNS = %+v, esperado %v", state, servers)
	}
}

func TestDNSManualAndAutomaticFollowQualifiedResolver(t *testing.T) {
	dns := testResolver(t)
	manual := &networkconfig.DNSConfiguration{Mode: networkconfig.DNSManual, Servers: []string{"10.0.0.5", "fd00::3"}}
	automatic := &networkconfig.DNSConfiguration{Mode: networkconfig.DNSAutomatic}
	expectDNS(t, dns, "10.0.0.2")
	if err := dns.prepare(manual, nil); err != nil {
		t.Fatal(err)
	}
	if err := dns.reconcile(manual, nil); err != nil {
		t.Fatal(err)
	}
	expectDNS(t, dns, "10.0.0.5", "fd00::3")
	payload, err := os.ReadFile(dns.path)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(payload), "rotate") || !strings.Contains(string(payload), "search lab.internal\noptions timeout:1\n") {
		t.Fatalf("configuração manual inesperada: %s", payload)
	}
	// The system's publisher may refresh its own file independently in either mode.
	writeResolverFixture(t, filepath.Join(dns.directory, automaticResolver), "nameserver 10.0.0.9\n")
	expectDNS(t, dns, "10.0.0.5", "fd00::3")
	if err := dns.reconcile(automatic, manual); err != nil {
		t.Fatal(err)
	}
	expectDNS(t, dns, "10.0.0.9")
}

func TestDNSReturnAndReconstructionUsePersistedProfile(t *testing.T) {
	dns := testResolver(t)
	manual := &networkconfig.DNSConfiguration{Mode: networkconfig.DNSManual, Servers: []string{"10.0.0.5"}}
	initial := journal{Confirmed: emptyConfiguration()}
	next := initial
	desired := emptyConfiguration()
	desired.DNS = manual
	next.Proposal = &desired
	next.Actor = 7
	next.Operation = &networkconfig.Operation{ID: "dns", Status: networkconfig.StatusAwaitingConfirmation}
	ex := &executor{dns: dns, filename: filepath.Join(t.TempDir(), "journal.json")}
	if err := ex.save(next); err != nil {
		t.Fatal(err)
	}
	if err := dns.reconcile(manual, nil); err != nil {
		t.Fatal(err)
	}
	persisted, err := loadJournal(ex.filename)
	if err != nil {
		t.Fatal(err)
	}
	// Mark a premature restart by recovering to the previous journal state.
	if err := dns.reconcile(persisted.Confirmed.DNS, persisted.Proposal.DNS); err != nil {
		t.Fatal(err)
	}
	expectDNS(t, dns, "10.0.0.2")
	// A confirmed manual profile is recreated on the next executor start.
	persisted.Confirmed = *persisted.Proposal
	persisted.Proposal = nil
	if err := ex.save(persisted); err != nil {
		t.Fatal(err)
	}
	persisted, err = loadJournal(ex.filename)
	if err != nil {
		t.Fatal(err)
	}
	if err := dns.reconcile(persisted.Confirmed.DNS, nil); err != nil {
		t.Fatal(err)
	}
	expectDNS(t, dns, "10.0.0.5")
}

func TestDNSExternalResolverAndModulesRemainReadOnly(t *testing.T) {
	dns := testResolver(t)
	manual := &networkconfig.DNSConfiguration{Mode: networkconfig.DNSManual, Servers: []string{"10.0.0.5"}}
	writeResolverFixture(t, dns.nssPath, "hosts: files resolve [!UNAVAIL=return] dns\n")
	if err := dns.prepare(manual, nil); err == nil || dns.status(true).Writable {
		t.Fatal("resolvedor configurado por outro módulo foi aceito")
	}
	writeResolverFixture(t, dns.nssPath, "hosts: files dns\n")
	active := filepath.Join(dns.directory, currentResolver)
	if err := os.Remove(active); err != nil {
		t.Fatal(err)
	}
	outside := filepath.Join(filepath.Dir(dns.directory), "externo.conf")
	writeResolverFixture(t, outside, "nameserver 10.0.0.9\n")
	if err := os.Symlink(outside, active); err != nil {
		t.Fatal(err)
	}
	if err := dns.reconcile(manual, nil); err == nil || dns.status(true).Writable {
		t.Fatal("caminho de resolvedor externo foi aceito")
	}
	payload, err := os.ReadFile(outside)
	if err != nil || string(payload) != "nameserver 10.0.0.9\n" {
		t.Fatalf("DNS externo foi modificado: %q, %v", payload, err)
	}
}

func TestDNSInvalidAutomaticSourceLeavesUnrelatedNetworkOperationsAvailable(t *testing.T) {
	dns := testResolver(t)
	manual := &networkconfig.DNSConfiguration{Mode: networkconfig.DNSManual, Servers: []string{"10.0.0.5"}}
	automatic := &networkconfig.DNSConfiguration{Mode: networkconfig.DNSAutomatic}
	writeResolverFixture(t, filepath.Join(dns.directory, automaticResolver), "search lab.internal\nnameserver inválido\nnameserver ::\n")
	if err := dns.prepare(manual, automatic); err == nil || dns.status(true).Writable {
		t.Fatal("fonte automática sem servidores válidos foi aceita")
	}
	if err := dns.verify(automatic, automatic); err != nil {
		t.Fatalf("configuração automática indisponível interferiu na rede: %v", err)
	}
	if err := dns.recover(automatic); err != nil {
		t.Fatalf("recuperação automática indisponível bloqueou a inicialização: %v", err)
	}
}

func TestDNSBootRepairsExplicitAutomaticProfileOnQualifiedResolver(t *testing.T) {
	dns := testResolver(t)
	manual := &networkconfig.DNSConfiguration{Mode: networkconfig.DNSManual, Servers: []string{"10.0.0.5"}}
	automatic := &networkconfig.DNSConfiguration{Mode: networkconfig.DNSAutomatic}
	if err := dns.reconcile(manual, nil); err != nil {
		t.Fatal(err)
	}
	if err := dns.recover(automatic); err != nil {
		t.Fatal(err)
	}
	expectDNS(t, dns, "10.0.0.2")
}
