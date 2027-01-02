package main

import (
	"bufio"
	"compress/gzip"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"os"
)

type flowKey struct {
	From, To     uint32
	Sport, Dport uint16
}

type target struct {
	Key          flowKey
	FromUS, ToUS int64
	Count        int
	GapUS        int64
}

type timeSlice struct {
	StartUS int64
	EndUS   int64
}

type cohortObservation struct {
	Packets  []int
	MaxGapUS int64
}

type packetStamp struct {
	AtUS     int64
	Sequence uint16
	SSRC     uint32
}

type watch struct {
	target
	packets         int
	firstSSRC       uint32
	seen            [8192]byte
	last, edge, gap int64
	cohort          cohortObservation
	timeline        []packetStamp
}

type inputs struct {
	SHA256         string
	Records        int
	StartUS, EndUS int64
	Targets        []target
	Windows        []timeSlice
	Timeline       bool
}

func packet(frame []byte) (flowKey, uint16, uint32, bool) {
	return packetFor(frame, 18, 60)
}

func packetFor(frame []byte, payload byte, ipLength uint16) (flowKey, uint16, uint32, bool) {
	if len(frame) < 54 || binary.BigEndian.Uint16(frame[12:14]) != 0x0800 {
		return flowKey{}, 0, 0, false
	}
	ip := frame[14:]
	header := int(ip[0]&15) * 4
	if ip[0]>>4 != 4 || header < 20 || len(ip) < header+20 || ip[9] != 17 ||
		binary.BigEndian.Uint16(ip[2:4]) != ipLength || binary.BigEndian.Uint16(ip[6:8])&0x3fff != 0 {
		return flowKey{}, 0, 0, false
	}
	udp := ip[header:]
	rtp := udp[8:]
	if rtp[0] != 0x80 || rtp[1]&0x7f != payload {
		return flowKey{}, 0, 0, false
	}
	key := flowKey{
		From: binary.BigEndian.Uint32(ip[12:16]), To: binary.BigEndian.Uint32(ip[16:20]),
		Sport: binary.BigEndian.Uint16(udp[0:2]), Dport: binary.BigEndian.Uint16(udp[2:4]),
	}
	return key, binary.BigEndian.Uint16(rtp[2:4]), binary.BigEndian.Uint32(rtp[8:12]), true
}

func (w *watch) observe(at int64, sequence uint16, ssrc uint32, control inputs) error {
	if control.Timeline {
		if at >= control.StartUS && at < control.EndUS {
			if len(w.timeline) >= 512 {
				return fmt.Errorf("fluxo excedeu o limite de 512 amostras no recorte")
			}
			w.timeline = append(w.timeline, packetStamp{at, sequence, ssrc})
		}
		return nil
	}
	if len(control.Windows) != 0 {
		for i, interval := range control.Windows {
			if at >= interval.StartUS && at < interval.EndUS {
				w.cohort.Packets[i]++
				break
			}
		}
		// The preselected reservations span the whole diagnostic window.
		if at >= control.StartUS && at < control.EndUS && at > w.last {
			if w.last != 0 && at-w.last > w.cohort.MaxGapUS {
				w.cohort.MaxGapUS = at - w.last
			}
			w.last = at
		}
		return nil
	}
	if w.last == 0 {
		w.firstSSRC = ssrc
	}
	if ssrc != w.firstSSRC {
		return fmt.Errorf("SSRC mudou dentro de uma reserva auditada")
	}
	slot, mask := sequence>>3, byte(1<<(sequence&7))
	if control.StartUS <= at && at < control.EndUS {
		w.packets++
		if w.seen[slot]&mask == 0 && w.last != 0 && at-w.last > w.gap {
			w.edge, w.gap = w.last, at-w.last
		}
	}
	w.seen[slot] |= mask
	if at > w.last {
		w.last = at
	}
	return nil
}

func run() error {
	if len(os.Args) == 4 && os.Args[1] == "--bridge-cadence" {
		return runBridgeCadence(os.Args[2], os.Args[3])
	}
	if len(os.Args) == 4 && os.Args[1] == "--bridge-extract" {
		return extractBridgeWindow(os.Args[2], os.Args[3])
	}
	if len(os.Args) != 3 {
		return fmt.Errorf("uso: scanner INSUMOS.JSON RTP.PCAP.GZ")
	}
	raw, err := os.ReadFile(os.Args[1])
	if err != nil {
		return err
	}
	var control inputs
	if err := json.Unmarshal(raw, &control); err != nil {
		return err
	}
	if control.Records <= 0 || len(control.Targets) == 0 || control.EndUS <= control.StartUS {
		return fmt.Errorf("janela, registros ou fluxos ausentes")
	}
	if control.Timeline && (len(control.Windows) != 0 || len(control.Targets) > 128 ||
		control.EndUS-control.StartUS > 2_000_000) {
		return fmt.Errorf("recorte limitado a 128 fluxos por dois segundos")
	}
	if len(control.Windows) > 16 {
		return fmt.Errorf("máximo de 16 janelas de coorte")
	}
	previousEnd := control.StartUS
	for _, interval := range control.Windows {
		if interval.StartUS < previousEnd || interval.StartUS >= interval.EndUS || interval.EndUS > control.EndUS {
			return fmt.Errorf("janela de coorte inválida ou sobreposta")
		}
		previousEnd = interval.EndUS
	}
	index := make(map[flowKey][]*watch)
	watches := make([]watch, len(control.Targets))
	for i, item := range control.Targets {
		if item.FromUS >= item.ToUS || (!control.Timeline && len(control.Windows) == 0 && (item.Count <= 0 || item.GapUS < 0)) ||
			((control.Timeline || len(control.Windows) != 0) && (item.FromUS > control.StartUS || item.ToUS < control.EndUS)) {
			return fmt.Errorf("reserva inválida no fluxo %d", i)
		}
		for _, previous := range index[item.Key] {
			if item.FromUS <= previous.ToUS && previous.FromUS <= item.ToUS {
				return fmt.Errorf("reservas com tupla e intervalo sobrepostos")
			}
		}
		watches[i].target = item
		if len(control.Windows) != 0 {
			watches[i].cohort.Packets = make([]int, len(control.Windows))
		}
		index[item.Key] = append(index[item.Key], &watches[i])
	}
	err = scanCapture(os.Args[2], control.Records, control.SHA256, func(at int64, frame []byte, _ uint32) error {
		if control.StartUS-1_000_000 <= at && at <= control.EndUS+1_000_000 {
			key, sequence, ssrc, valid := packet(frame)
			if valid {
				for _, target := range index[key] {
					if target.FromUS <= at && at <= target.ToUS {
						return target.observe(at, sequence, ssrc, control)
					}
				}
			}
		}
		return nil
	})
	if err != nil {
		return err
	}
	if control.Timeline {
		observations := make([][]packetStamp, len(watches))
		for i, item := range watches {
			observations[i] = item.timeline
		}
		return json.NewEncoder(os.Stdout).Encode(observations)
	}
	if len(control.Windows) != 0 {
		observations := make([]cohortObservation, len(watches))
		for i, item := range watches {
			observations[i] = item.cohort
		}
		return json.NewEncoder(os.Stdout).Encode(observations)
	}
	intervals := make([][2]int64, len(watches))
	for i, item := range watches {
		if item.packets != item.Count || item.gap != item.GapUS {
			return fmt.Errorf("fluxo %d com métricas divergentes: pacotes %d/%d, hiato %d/%d",
				i, item.packets, item.Count, item.gap, item.GapUS)
		}
		intervals[i] = [2]int64{item.edge, item.edge + item.gap}
	}
	return json.NewEncoder(os.Stdout).Encode(intervals)
}

// The visitor must consume the frame before returning. The reader reuses its buffer.
func scanCapture(path string, expectedRecords int, expectedSHA256 string, visit func(int64, []byte, uint32) error) error {
	file, err := os.Open(path)
	if err != nil {
		return err
	}
	defer file.Close()
	hash := sha256.New()
	zipped, err := gzip.NewReader(io.TeeReader(bufio.NewReaderSize(file, 1<<20), hash))
	if err != nil {
		return err
	}
	defer zipped.Close()
	stream := bufio.NewReaderSize(zipped, 1<<20)
	var header [24]byte
	le := binary.LittleEndian
	if _, err := io.ReadFull(stream, header[:]); err != nil {
		return err
	}
	if le.Uint32(header[:4]) != 0xa1b2c3d4 || le.Uint32(header[20:]) != 1 || le.Uint32(header[16:]) != 96 {
		return fmt.Errorf("esperado PCAP Ethernet de microssegundos com snaplen 96")
	}
	records := 0
	for {
		record, err := stream.Peek(16)
		if err == io.EOF && len(record) == 0 {
			break
		}
		if err != nil {
			return err
		}
		records++
		micros := le.Uint32(record[4:8])
		length := int(le.Uint32(record[8:12]))
		if micros >= 1_000_000 || length <= 0 || length > 96 || uint32(length) > le.Uint32(record[12:]) {
			return fmt.Errorf("cabeçalho PCAP inválido no registro %d", records)
		}
		at := int64(le.Uint32(record[:4]))*1_000_000 + int64(micros)
		frame, err := stream.Peek(16 + length)
		if err != nil {
			return err
		}
		if err := visit(at, frame[16:], le.Uint32(frame[12:16])); err != nil {
			return err
		}
		if _, err := stream.Discard(16 + length); err != nil {
			return err
		}
	}
	if records != expectedRecords || fmt.Sprintf("%x", hash.Sum(nil)) != expectedSHA256 {
		return fmt.Errorf("hash da captura ou número de registros diverge do laudo")
	}
	return nil
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

type bridgePeer struct {
	Address          uint32
	NG               uint16
	PortMin, PortMax uint16
	Caller           bool
}

type bridgeCadenceInput struct {
	SHA256         string
	Records        int
	StartUS, EndUS int64
	SBC            uint32
	Peers          []bridgePeer
}

type egressGap struct {
	StartUS, EndUS int64
	IngressRecords int
}

const cadenceBinUS = 1000

type cadenceBin struct {
	ingress, egress uint32
}

type cadenceLeg struct {
	NG                                             uint16
	Direction                                      string
	IngressRecords, EgressRecords, BackwardRecords int
	Gaps                                           []egressGap
	startUS, lastUS                                int64
	bins                                           []cadenceBin
}

func (leg *cadenceLeg) observe(at int64, ingress bool) {
	if at < leg.lastUS {
		leg.BackwardRecords++
	}
	leg.lastUS = at
	index := (at - leg.startUS) / cadenceBinUS
	if ingress {
		leg.IngressRecords++
		leg.bins[index].ingress++
	} else {
		leg.EgressRecords++
		leg.bins[index].egress++
	}
}

func (leg *cadenceLeg) collectGaps() {
	lastEgress := -1
	ingress := 0
	for index, bin := range leg.bins {
		if bin.egress == 0 {
			ingress += int(bin.ingress)
			continue
		}
		if lastEgress >= 0 && (index-lastEgress-1)*cadenceBinUS >= 5000 {
			start := leg.startUS + int64(lastEgress+1)*cadenceBinUS
			end := leg.startUS + int64(index)*cadenceBinUS
			leg.Gaps = append(leg.Gaps, egressGap{start, end, ingress})
		}
		lastEgress, ingress = index, 0
	}
}

func runBridgeCadence(inputPath, capturePath string) error {
	raw, err := os.ReadFile(inputPath)
	if err != nil {
		return err
	}
	var control bridgeCadenceInput
	if err := json.Unmarshal(raw, &control); err != nil {
		return err
	}
	if len(control.SHA256) != 64 || control.Records <= 0 || control.SBC == 0 ||
		control.StartUS <= 0 || control.StartUS >= control.EndUS || control.EndUS-control.StartUS > 1800_000_000 || len(control.Peers) == 0 {
		return fmt.Errorf("perfil Bridge incompleto")
	}

	peers := make(map[uint32]bridgePeer)
	type key struct {
		ng      uint16
		forward bool
	}
	legs := make(map[key]*cadenceLeg)
	var ordered []*cadenceLeg
	for _, peer := range control.Peers {
		if peer.Address == 0 || peer.Address == control.SBC || peer.NG == 0 ||
			peer.PortMin < 1024 || peer.PortMin > peer.PortMax || peers[peer.Address].Address != 0 {
			return fmt.Errorf("peer Bridge ou faixa de relay inválida")
		}
		peers[peer.Address] = peer
		for _, forward := range []bool{true, false} {
			id := key{peer.NG, forward}
			if legs[id] == nil {
				direction := "reverse"
				if forward {
					direction = "forward"
				}
				bins := (control.EndUS - control.StartUS + cadenceBinUS - 1) / cadenceBinUS
				leg := &cadenceLeg{NG: peer.NG, Direction: direction, startUS: control.StartUS,
					bins: make([]cadenceBin, bins)}
				legs[id] = leg
				ordered = append(ordered, leg)
			}
		}
	}
	err = scanCapture(capturePath, control.Records, control.SHA256, func(at int64, frame []byte, _ uint32) error {
		if at < control.StartUS || at >= control.EndUS {
			return nil
		}
		flow, _, _, valid := packetFor(frame, 8, 200)
		if !valid {
			return nil
		}
		var peer bridgePeer
		var port uint16
		ingress := flow.To == control.SBC
		switch {
		case ingress:
			peer, port = peers[flow.From], flow.Dport
		case flow.From == control.SBC:
			peer, port = peers[flow.To], flow.Sport
		default:
			return nil
		}
		if peer.Address == 0 {
			return nil
		}
		if port < peer.PortMin || port > peer.PortMax {
			return fmt.Errorf("RTP PCMA observado fora da faixa do relay")
		}
		legs[key{peer.NG, ingress == peer.Caller}].observe(at, ingress)
		return nil
	})
	if err != nil {
		return err
	}
	for _, leg := range ordered {
		if leg.IngressRecords == 0 || leg.EgressRecords == 0 {
			return fmt.Errorf("perna Bridge sem ingressos ou egressos: %d/%s", leg.NG, leg.Direction)
		}
		leg.collectGaps()
	}
	return json.NewEncoder(os.Stdout).Encode(ordered)
}

// Keep original Ethernet frames, wire lengths and microsecond timestamps.
func extractBridgeWindow(inputPath, capturePath string) error {
	raw, err := os.ReadFile(inputPath)
	if err != nil {
		return err
	}
	var control bridgeCadenceInput
	if err := json.Unmarshal(raw, &control); err != nil {
		return err
	}
	if len(control.SHA256) != 64 || control.Records <= 0 || control.StartUS <= 0 ||
		control.EndUS <= control.StartUS || control.EndUS-control.StartUS > 2_000_000 {
		return fmt.Errorf("o recorte de cabeçalhos exige uma janela válida de até dois segundos")
	}
	output := bufio.NewWriterSize(os.Stdout, 1<<20)
	le := binary.LittleEndian
	var global [24]byte
	le.PutUint32(global[0:4], 0xa1b2c3d4)
	le.PutUint16(global[4:6], 2)
	le.PutUint16(global[6:8], 4)
	le.PutUint32(global[16:20], 96)
	le.PutUint32(global[20:24], 1)
	if _, err := output.Write(global[:]); err != nil {
		return err
	}
	var records int
	err = scanCapture(capturePath, control.Records, control.SHA256, func(at int64, frame []byte, length uint32) error {
		if at < control.StartUS || at >= control.EndUS {
			return nil
		}
		if _, _, _, valid := packetFor(frame, 8, 200); !valid {
			return nil
		}
		var header [16]byte
		le.PutUint32(header[:4], uint32(at/1_000_000))
		le.PutUint32(header[4:8], uint32(at%1_000_000))
		le.PutUint32(header[8:12], uint32(len(frame)))
		le.PutUint32(header[12:], length)
		if _, err := output.Write(header[:]); err != nil {
			return err
		}
		if _, err := output.Write(frame); err != nil {
			return err
		}
		records++
		return nil
	})
	if err != nil {
		return err
	}
	if records == 0 {
		return fmt.Errorf("a janela não contém RTP PCMA")
	}
	return output.Flush()
}
