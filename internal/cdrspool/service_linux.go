//go:build linux

package cdrspool

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"os"
	"path/filepath"
	"time"
)

const (
	replayInterval = time.Second
	replayDeadline = 5 * time.Second
	stopDeadline   = 10 * time.Second
)

// ServiceConfig names the directories provisioned by the service manager. The
// admission directory is private to the producer. The optional metrics directory
// belongs to the producer and is traversable only by its read-only metrics group.
type ServiceConfig struct {
	Node, StateDir, AdmissionSocket, MetricsSocket string
	RoutingStateDir                                string
	RoutingJournal                                 string
	RoutingSink                                    Sink
	RTCPWindowStateDir, RTCPWindowJournal          string
	RTCPWindowSink                                 Sink
	EVI                                            EVIConfig
	Limits                                         Limits
}

type admissionDescriptor struct {
	Node       string `json:"node"`
	Generation string `json:"generation"`
	Socket     string `json:"socket"`
}

// EVIConfig enables one-way ingestion from the configured OpenSIPS
// publisher. WriterGID is the dedicated supplementary group of both services.
type EVIConfig struct {
	Socket       string
	Journal      string
	PublisherUID uint32
	WriterGID    uint32
	Batch        bool // Requires the writer to publish a recoverable journal.
}

// Run admits records until canceled and attempts transactional replay in a
// separate worker. A sink outage does not stop local admission or metrics.
func Run(ctx context.Context, config ServiceConfig, sink Sink) (result error) {
	if sink == nil || !filepath.IsAbs(config.StateDir) || config.StateDir != filepath.Clean(config.StateDir) {
		return ErrInvalid
	}
	if path := config.EVI.Journal; path != "" && (!filepath.IsAbs(path) || filepath.Clean(path) != path) {
		return ErrInvalid
	}
	rtcpWindows := config.RTCPWindowJournal != "" || config.RTCPWindowStateDir != ""
	if rtcpWindows && (config.RTCPWindowJournal == "" || config.RTCPWindowStateDir == "" || config.RTCPWindowSink == nil) {
		return ErrInvalid
	}
	if config.EVI.Batch {
		if config.EVI.Socket == "" || config.EVI.Journal == "" {
			return ErrInvalid
		}
		if err := validateJournalDirectory(config.EVI.Journal, config.EVI.PublisherUID, config.EVI.WriterGID); err != nil {
			return err
		}
	}
	private := filepath.Dir(config.AdmissionSocket)
	if err := validateDirectories(private, config.StateDir, config.MetricsSocket, config.EVI.Socket, config.EVI.Journal); err != nil {
		return err
	}
	supervisor, err := startAdmissionSupervisor(config.AdmissionSocket, config.Node, config.StateDir, config.Limits)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithCancel(ctx)
	replayDone := make(chan struct{})
	go func() {
		defer close(replayDone)
		replayPending(ctx, supervisor.spool, sink, "cdr", nil)
	}()
	defer func() {
		cancel()
		stop, done := context.WithTimeout(context.Background(), stopDeadline)
		defer done()
		result = errors.Join(result, supervisor.shutdown(stop), waitAdmission(stop, replayDone))
	}()

	ended := make(chan error, 3)
	if config.EVI.Socket != "" || config.EVI.Journal != "" || (!rtcpWindows && config.EVI != (EVIConfig{})) {
		receiver, err := listenEVI(ctx, config.EVI.Socket, config.EVI.PublisherUID, config.EVI.WriterGID)
		if err != nil {
			return err
		}
		done := make(chan struct{})
		go func() {
			defer close(done)
			ended <- receiver.serve(config.Node, supervisor.spool, config.EVI.Batch)
		}()
		defer func() {
			stop, cancel := context.WithTimeout(context.Background(), stopDeadline)
			defer cancel()
			result = errors.Join(result, receiver.close(), waitAdmission(stop, done))
		}()
	}
	if config.EVI.Journal != "" {
		cursor, err := loadJournalCursor(config.StateDir)
		if err != nil {
			return err
		}
		if config.MetricsSocket != "" {
			supervisor.journal = &journalMetrics{}
		}
		journalCtx, stopJournal := context.WithCancel(ctx)
		journalDone := make(chan struct{})
		go func() {
			defer close(journalDone)
			replayJournal(journalCtx, config.EVI.Journal, config.StateDir, config.Node,
				config.EVI.PublisherUID, config.EVI.WriterGID, cursor, supervisor.spool, supervisor.journal, parseJournalLine, "cdr")
		}()
		defer func() {
			stopJournal()
			stop, done := context.WithTimeout(context.Background(), stopDeadline)
			defer done()
			result = errors.Join(result, waitAdmission(stop, journalDone))
		}()
	}
	if config.RoutingStateDir != "" || config.RoutingJournal != "" {
		stopRouting, metrics, err := startRoutingReplay(ctx, config, private)
		if err != nil {
			slog.Warn("routing trace replay unavailable; CDR remains active", "kind", fmt.Sprintf("%T", err))
		} else {
			supervisor.routing = metrics
			defer func() { result = errors.Join(result, stopRouting()) }()
		}
	}
	if rtcpWindows {
		stopWindows, err := startRTCPWindowReplay(ctx, config, private)
		if err != nil {
			slog.Warn("RTCP window replay unavailable; CDR remains active", "kind", fmt.Sprintf("%T", err))
		} else {
			defer func() { result = errors.Join(result, stopWindows()) }()
		}
	}
	if config.MetricsSocket != "" {
		server, listener, err := supervisor.metricsEndpoint(config.MetricsSocket, true, config.EVI)
		if err != nil {
			return err
		}
		defer listener.Close()
		go func() { ended <- server.Serve(listener) }()
		defer func() {
			stop, done := context.WithTimeout(context.Background(), stopDeadline)
			defer done()
			result = errors.Join(result, server.Shutdown(stop))
		}()
	}
	endpoint := supervisor.current
	path := filepath.Join(private, "admission.json")
	if err := writeAdmissionDescriptor(path, admissionDescriptor{
		Node: endpoint.node, Generation: endpoint.generation, Socket: config.AdmissionSocket,
	}); err != nil {
		return err
	}
	defer func() { result = errors.Join(result, os.Remove(path)) }()

	go func() {
		for {
			conn, err := endpoint.accept()
			if err != nil {
				ended <- err
				return
			}
			_ = endpoint.serveAccepted(conn, supervisor.spool)
		}
	}()
	select {
	case <-ctx.Done():
		return nil
	case err := <-ended:
		return err
	}
}

func startRoutingReplay(ctx context.Context, config ServiceConfig, admissionDir string) (func() error, *routingReplayMetrics, error) {
	state := config.RoutingStateDir
	path := config.RoutingJournal
	if path == "" && config.EVI.Journal != "" {
		path = config.EVI.Journal + ".routing"
	}
	if config.RoutingSink == nil || !filepath.IsAbs(state) || filepath.Clean(state) != state ||
		!filepath.IsAbs(path) || filepath.Clean(path) != path || path == config.EVI.Journal ||
		path == config.EVI.Journal+".sealed" || path+".sealed" == config.EVI.Journal ||
		len(path)+len(".sealed") >= 4096 || len(filepath.Base(path))+len(".sealed") > 255 {
		return nil, nil, ErrInvalid
	}
	directories := []string{config.MetricsSocket, config.EVI.Socket, config.EVI.Journal, filepath.Join(state, journalCursorName)}
	if filepath.Dir(path) != filepath.Dir(config.EVI.Journal) {
		directories = append(directories, path)
	}
	if err := validateDirectories(admissionDir, config.StateDir, directories...); err != nil {
		return nil, nil, err
	}
	metrics := &routingReplayMetrics{}
	stop, err := startJournalWorkers(ctx, config, state, path, config.RoutingSink, parseRoutingLine, "routing", metrics)
	if err != nil {
		return nil, nil, err
	}
	return stop, metrics, nil
}

func startJournalWorkers(ctx context.Context, config ServiceConfig, state, path string, sink Sink,
	decode journalDecoder, stream string, metrics *routingReplayMetrics,
) (func() error, error) {
	limits := Limits{Events: min(config.Limits.Events, 1024), Bytes: min(config.Limits.Bytes, 4<<20)}
	spool, err := Open(state, limits)
	if err != nil {
		return nil, err
	}
	cursor, err := loadJournalCursor(state)
	if err != nil {
		return nil, errors.Join(err, spool.Close())
	}
	var journalStats *journalMetrics
	if metrics != nil {
		metrics.limits = limits
		journalStats = &metrics.journal
	}
	run, cancel := context.WithCancel(ctx)
	journalDone, sinkDone := make(chan struct{}), make(chan struct{})
	if metrics != nil {
		metrics.path, metrics.uid, metrics.gid = path, config.EVI.PublisherUID, config.EVI.WriterGID
		metrics.worker, metrics.workerDone = run, journalDone
	}
	go func() {
		defer close(journalDone)
		replayJournal(run, path, state, config.Node, config.EVI.PublisherUID, config.EVI.WriterGID,
			cursor, spool, journalStats, decode, stream)
	}()
	go func() {
		defer close(sinkDone)
		replayPending(run, spool, sink, stream, metrics)
	}()
	return func() error {
		cancel()
		stop, done := context.WithTimeout(context.Background(), stopDeadline)
		defer done()
		if err := errors.Join(waitAdmission(stop, journalDone), waitAdmission(stop, sinkDone)); err != nil {
			return err
		}
		return spool.Close()
	}, nil
}

func writeAdmissionDescriptor(path string, descriptor admissionDescriptor) error {
	file, err := os.CreateTemp(filepath.Dir(path), ".admission-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	err = json.NewEncoder(file).Encode(descriptor)
	if err = errors.Join(err, file.Close()); err != nil {
		return err
	}
	return os.Rename(file.Name(), path)
}

func validateDirectories(admission, state string, sockets ...string) error {
	directories := []string{admission, state}
	for _, path := range sockets {
		if path != "" {
			directories = append(directories, filepath.Dir(path))
		}
	}
	var previous []os.FileInfo
	var resolved []string
	for _, directory := range directories {
		physical, err := filepath.EvalSymlinks(directory)
		if err != nil {
			return err
		}
		info, err := os.Stat(physical)
		if err != nil {
			return err
		}
		for prior, earlier := range previous {
			if overlaps(directory, directories[prior]) || overlaps(physical, resolved[prior]) || os.SameFile(info, earlier) {
				return errors.New("CDR state and socket directories must be separate")
			}
		}
		previous = append(previous, info)
		resolved = append(resolved, physical)
	}
	return nil
}

func overlaps(first, second string) bool {
	inside := func(root, candidate string) bool {
		rel, err := filepath.Rel(root, candidate)
		return err == nil && filepath.IsLocal(rel)
	}
	return inside(first, second) || inside(second, first)
}

func replayPending(ctx context.Context, spool *Spool, sink Sink, stream string, metrics *routingReplayMetrics) {
	ticker := time.NewTicker(replayInterval)
	defer ticker.Stop()
	var previouslyFailed bool
	for ctx.Err() == nil {
		replayCtx, cancel := context.WithTimeout(ctx, replayDeadline)
		err := spool.Replay(replayCtx, sink)
		cancel()
		if ctx.Err() == nil && metrics != nil {
			metrics.observeDelivery(spool, err)
		}
		if err != nil && ctx.Err() == nil && !previouslyFailed {
			// PostgreSQL errors may include private connection or event details.
			slog.Warn("Spool replay unavailable; records remain queued", "stream", stream, "kind", fmt.Sprintf("%T", err))
		}
		if err == nil && previouslyFailed {
			slog.Info("Spool replay recovered", "stream", stream)
		}
		previouslyFailed = err != nil
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}
