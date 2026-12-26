//go:build linux

// Sonda de uma interface virtio-net em um initramfs Debian descartável.
package main

import (
	"bytes"
	"encoding/base64"
	"encoding/binary"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"
)

const (
	ifaceName = "p5guest"
	address   = "192.168.58.20"
	clientIP  = "192.168.58.10"
	port      = 23876
	packets   = 100
)

func command(name string, args ...string) ([]byte, error) {
	out, err := exec.Command(name, args...).CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("%s %v: %w: %s", name, args, err, out)
	}
	return out, nil
}

func setup(addresses ...string) error {
	if err := os.Setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin"); err != nil {
		return err
	}
	for _, mount := range []struct{ path, kind string }{
		{"/proc", "proc"}, {"/sys", "sysfs"}, {"/dev", "devtmpfs"},
	} {
		if err := os.MkdirAll(mount.path, 0755); err != nil {
			return err
		}
		if err := syscall.Mount(mount.kind, mount.path, mount.kind, 0, ""); err != nil {
			return fmt.Errorf("montagem de %s: %w", mount.path, err)
		}
	}
	if _, err := command("modprobe", "virtio_net"); err != nil {
		return err
	}
	interfaces, err := filepath.Glob("/sys/bus/virtio/drivers/virtio_net/virtio*/net/*")
	if err != nil || len(interfaces) != 1 {
		return fmt.Errorf("esperada uma interface virtio_net: %v (%v)", interfaces, err)
	}
	if _, err := command("ip", "link", "set", filepath.Base(interfaces[0]), "name", ifaceName); err != nil {
		return err
	}
	for _, cidr := range addresses {
		if _, err := command("ip", "addr", "add", cidr, "dev", ifaceName); err != nil {
			return err
		}
	}
	if _, err := command("ip", "link", "set", ifaceName, "up"); err != nil {
		return err
	}
	for _, family := range []string{"-4", "-6"} {
		routes, err := command("ip", family, "route", "show", "table", "all", "default")
		if err != nil || len(bytes.TrimSpace(routes)) > 0 {
			return fmt.Errorf("rota padrão no guest (%s): %s (%v)", family, routes, err)
		}
	}
	return nil
}

func snapshot(proof io.Writer, label string) error {
	out, err := command("ip", "-j", "-s", "-d", "link", "show", "dev", ifaceName)
	if err != nil {
		return err
	}
	_, err = fmt.Fprintf(proof, "LUMINOR_GUEST_%s=%s\n", label, bytes.TrimSpace(out))
	return err
}

func run() error {
	_, err := os.Stat(filepath.Join(bridgeInputs, "load.json"))
	if os.IsNotExist(err) {
		_, err = os.Stat(filepath.Join(bridgeInputs, "uac.xml"))
	}
	bridge := err == nil
	if err != nil && !os.IsNotExist(err) {
		return err
	}
	addresses := []string{address + "/24"}
	var load bridgeLoad
	if bridge {
		load, err = readBridgeLoad()
		if err != nil {
			return err
		}
		addresses = nil
		for index, shard := range load.endpoints() {
			prefix := "/32"
			if index == 0 {
				prefix = "/24"
			}
			addresses = append(addresses, shard.UACIP+prefix, shard.UASIP+"/32")
		}
	}
	if err := setup(addresses...); err != nil {
		return err
	}
	proof, err := os.OpenFile("/dev/ttyS1", os.O_WRONLY|syscall.O_NOCTTY, 0)
	if err != nil {
		return fmt.Errorf("abertura do canal de evidência: %w", err)
	}
	defer proof.Close()
	if _, err := fmt.Fprintln(proof, "LUMINOR_GUEST_DRIVER=virtio_net"); err != nil {
		return err
	}
	if bridge {
		return runBridge(proof, load)
	}
	return runEcho(proof)
}

func runEcho(proof io.Writer) error {
	const pcap = "/virtio.pcap"
	log, err := os.Create("/tcpdump.log")
	if err != nil {
		return err
	}
	defer log.Close()
	capture := exec.Command("tcpdump", "-Z", "root", "-i", ifaceName, "-n", "--immediate-mode", "-U",
		"-s", "0", "-w", pcap, "udp port 23876")
	capture.Stderr = log
	if err := capture.Start(); err != nil {
		return err
	}
	defer func() {
		if capture.ProcessState == nil {
			capture.Process.Kill()
			capture.Wait()
		}
	}()
	deadline := time.Now().Add(5 * time.Second)
	for {
		status, err := os.ReadFile(log.Name())
		if err != nil {
			return err
		}
		if bytes.Contains(status, []byte("listening on "+ifaceName)) {
			break
		}
		if time.Now().After(deadline) {
			return fmt.Errorf("tcpdump sem prontidão: %s", status)
		}
		time.Sleep(20 * time.Millisecond)
	}
	if err := snapshot(proof, "BEFORE"); err != nil {
		return err
	}
	conn, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.ParseIP(address), Port: port})
	if err != nil {
		return err
	}
	defer conn.Close()
	if _, err := fmt.Fprintln(proof, "LUMINOR_GUEST_READY=1"); err != nil {
		return err
	}
	if err := conn.SetDeadline(time.Now().Add(35 * time.Second)); err != nil {
		return err
	}
	var message [64]byte
	var nonce [16]byte
	for sequence := uint32(0); sequence < packets; sequence++ {
		size, peer, err := conn.ReadFromUDP(message[:])
		if err != nil {
			return err
		}
		if size != 20 || peer.IP.String() != clientIP || binary.BigEndian.Uint32(message[:4]) != sequence {
			return fmt.Errorf("datagrama inesperado %d de %s", sequence, peer)
		}
		if sequence == 0 {
			copy(nonce[:], message[4:20])
		} else if !bytes.Equal(nonce[:], message[4:20]) {
			return fmt.Errorf("nonce divergente no datagrama %d", sequence)
		}
		if _, err := conn.WriteToUDP(message[:size], peer); err != nil {
			return err
		}
	}
	if err := snapshot(proof, "AFTER"); err != nil {
		return err
	}
	time.Sleep(250 * time.Millisecond)
	if err := capture.Process.Signal(os.Interrupt); err != nil {
		return err
	}
	if err := capture.Wait(); err != nil {
		return err
	}
	pcapBytes, err := os.ReadFile(pcap)
	if err != nil {
		return err
	}
	status, err := os.ReadFile(log.Name())
	if err != nil {
		return err
	}
	_, err = fmt.Fprintf(proof, "LUMINOR_GUEST_CAPTURE_LOG=%s\nLUMINOR_GUEST_PCAP=%s\nLUMINOR_GUEST_STATUS=0\n",
		base64.StdEncoding.EncodeToString(status), base64.StdEncoding.EncodeToString(pcapBytes))
	return err
}

func main() {
	// O processo init controla a vida do guest e encerra a captura antes de desligar.
	signal.Ignore(syscall.SIGPIPE)
	if err := run(); err != nil {
		fmt.Println("LUMINOR_GUEST_ERROR=" + err.Error())
	}
	if err := syscall.Reboot(syscall.LINUX_REBOOT_CMD_POWER_OFF); err != nil {
		fmt.Println("LUMINOR_GUEST_REBOOT_ERROR=" + err.Error())
	}
}
