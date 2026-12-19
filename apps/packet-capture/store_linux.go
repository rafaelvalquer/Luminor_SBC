package main

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

var captureID = regexp.MustCompile(`^[a-f0-9]{32}$`)

var (
	errPermission = errors.New("captura não autorizada")
	errMissing    = errors.New("captura inexistente")
	errConflict   = errors.New("captura em andamento ou indisponível neste estado")
	errStorage    = errors.New("armazenamento de captura indisponível ou insuficiente")
)

type record struct {
	captureRequest
	ID           string     `json:"id"`
	Owner        int64      `json:"owner_id"`
	Status       string     `json:"status"`
	Created      time.Time  `json:"created_at"`
	Started      *time.Time `json:"started_at,omitempty"`
	Ended        *time.Time `json:"ended_at,omitempty"`
	Expires      *time.Time `json:"expires_at,omitempty"`
	Size         int64      `json:"size_bytes"`
	Packets      int64      `json:"packets"`
	Dropped      *int64     `json:"dropped,omitempty"`
	Reason       string     `json:"reason,omitempty"`
	Downloadable bool       `json:"downloadable"`
}

type captureJob struct {
	id   string
	stop chan string
	done chan struct{}
}

type captureStore struct {
	mu        sync.Mutex
	root      *os.Root
	dir       *os.File
	records   map[string]record
	downloads map[string]int
	closing   bool
	p         policy
	active    *captureJob
}

func openStore(path string, p policy) (*captureStore, error) {
	root, err := os.OpenRoot(path)
	if err != nil {
		return nil, errStorage
	}
	dir, err := root.Open(".")
	if err != nil {
		root.Close()
		return nil, errStorage
	}
	s := &captureStore{root: root, dir: dir, p: p, records: make(map[string]record), downloads: make(map[string]int)}
	var capture, system unix.Stat_t
	if unix.Fstat(int(dir.Fd()), &capture) != nil || unix.Stat("/var/lib", &system) != nil ||
		capture.Dev == system.Dev || capture.Uid != uint32(os.Geteuid()) || capture.Mode&0077 != 0 {
		s.close()
		return nil, errStorage
	}
	if err := s.recover(); err != nil {
		s.close()
		return nil, err
	}
	return s, nil
}

func checkStorage() error {
	var state unix.Stat_t
	if unix.Stat(stateDirectory, &state) != nil {
		return errStorage
	}
	protected := []string{"/", "/var/lib", "/var/lib/postgresql", "/var/lib/luminor-cdr-spool", "/var/lib/luminor-cdr-routing", "/var/lib/luminor-sip-trace", "/var/lib/luminor-sbc-alpha"}
	file, err := os.OpenFile(filepath.Join(configDir, "observability-compiler.env"), os.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK, 0)
	if err == nil {
		defer file.Close()
		data, err := io.ReadAll(io.LimitReader(file, 4097))
		if err != nil || len(data) > 4096 {
			return errStorage
		}
		for _, line := range strings.Split(string(data), "\n") {
			key, value, valid := strings.Cut(line, "=")
			if !valid || (key != "LUMINOR_OBSERVABILITY_CDR_JOURNAL" && key != "LUMINOR_OBSERVABILITY_ROUTING_JOURNAL") {
				continue
			}
			if !filepath.IsAbs(value) || filepath.Clean(value) != value {
				return errStorage
			}
			parent := filepath.Dir(value)
			var journal unix.Stat_t
			if unix.Stat(parent, &journal) != nil {
				return errStorage
			}
			protected = append(protected, parent)
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return errStorage
	}
	for _, path := range protected {
		var other unix.Stat_t
		err := unix.Stat(path, &other)
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return errStorage
		}
		if err == nil && other.Dev == state.Dev {
			return errStorage
		}
	}
	return nil
}

func (s *captureStore) close() {
	s.dir.Close()
	s.root.Close()
}

func (s *captureStore) openRegular(name string) (*os.File, error) {
	f, err := s.root.OpenFile(name, os.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 {
		f.Close()
		return nil, errStorage
	}
	st, ok := info.Sys().(*syscall.Stat_t)
	if !ok || st.Nlink != 1 || st.Uid != uint32(os.Geteuid()) {
		f.Close()
		return nil, errStorage
	}
	return f, nil
}

func (s *captureStore) persist(r record) error {
	tmp := r.ID + ".tmp"
	f, err := s.root.OpenFile(tmp, os.O_WRONLY|os.O_CREATE|os.O_EXCL|unix.O_NOFOLLOW, 0600)
	if err != nil {
		return err
	}
	defer s.root.Remove(tmp)
	err = json.NewEncoder(f).Encode(r)
	if err == nil {
		err = f.Sync()
	}
	err = errors.Join(err, f.Close())
	if err != nil {
		return err
	}
	if err := s.root.Rename(tmp, r.ID+".json"); err != nil {
		return err
	}
	return s.dir.Sync()
}

func removeIfPresent(root *os.Root, name string) error {
	err := root.Remove(name)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	return err
}

func (s *captureStore) recover() error {
	entries, err := s.dir.ReadDir(-1)
	if err != nil || len(entries) > 10_000 {
		return errStorage
	}
	for _, file := range entries {
		name := file.Name()
		if len(name) == 36 && name[32:] == ".tmp" && captureID.MatchString(name[:32]) {
			if err := s.root.Remove(name); err != nil {
				return errStorage
			}
		}
	}
	for _, file := range entries {
		name := file.Name()
		if len(name) != 37 || name[32:] != ".json" || !captureID.MatchString(name[:32]) {
			continue
		}
		f, err := s.openRegular(name)
		if err != nil {
			return errStorage
		}
		var r record
		err = decode(io.LimitReader(f, 16_385), &r)
		f.Close()
		if err != nil || r.ID != name[:32] || r.Node != s.p.Node || r.Owner <= 0 {
			return errStorage
		}
		if r.Status == "running" || r.Status == "pending" || r.Status == "stopping" {
			if err := removeIfPresent(s.root, r.ID+".pcap"); err != nil {
				return errStorage
			}
			s.failed(&r, "executor_restarted")
			if err := s.persist(r); err != nil {
				return errStorage
			}
			audit("failed", r)
		}
		s.records[r.ID] = r
	}
	for _, file := range entries {
		name := file.Name()
		if len(name) == 37 && name[32:] == ".pcap" && captureID.MatchString(name[:32]) {
			if !s.records[name[:32]].Downloadable {
				if err := removeIfPresent(s.root, name); err != nil {
					return errStorage
				}
			}
		}
	}
	s.expire(time.Now().UTC())
	return nil
}

func (s *captureStore) failed(r *record, reason string) {
	now := time.Now().UTC()
	expires := now.Add(time.Duration(s.p.RetentionSeconds) * time.Second)
	r.Status, r.Reason, r.Ended, r.Expires = "failed", reason, &now, &expires
	r.Downloadable, r.Size, r.Packets = false, 0, 0
}

func (s *captureStore) expire(now time.Time) {
	for id, r := range s.records {
		if r.Expires == nil || now.Before(*r.Expires) || s.downloads[id] > 0 {
			continue
		}
		if r.Status == "expired" {
			if now.Sub(*r.Expires) >= time.Duration(s.p.RetentionSeconds)*time.Second && removeIfPresent(s.root, id+".json") == nil {
				delete(s.records, id)
			}
			continue
		}
		if err := removeIfPresent(s.root, id+".pcap"); err != nil {
			continue
		}
		r.Status, r.Reason, r.Downloadable = "expired", "retention_expired", false
		s.records[id] = r
		if s.persist(r) == nil {
			audit("expired", r)
		}
	}
}

func (s *captureStore) available() int64 {
	var fs unix.Statfs_t
	if unix.Fstatfs(int(s.dir.Fd()), &fs) != nil || fs.Bsize <= 0 {
		return 0
	}
	if fs.Bavail > uint64((1<<62)/fs.Bsize) {
		return 1 << 62
	}
	return int64(fs.Bavail) * fs.Bsize
}

func (s *captureStore) start(owner int64, req captureRequest, expression string) (record, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.expire(time.Now().UTC())
	if s.active != nil || s.closing {
		return record{}, errConflict
	}
	var used int64
	for _, r := range s.records {
		if r.Downloadable {
			used += r.Size
		}
	}
	if len(s.records) >= 1000 || used+req.MaxBytes > s.p.TotalBytes || s.available() < s.p.MinFreeBytes+req.MaxBytes {
		return record{}, errStorage
	}
	var id [16]byte
	if _, err := rand.Read(id[:]); err != nil {
		return record{}, errStorage
	}
	r := record{captureRequest: req, ID: hex.EncodeToString(id[:]), Owner: owner, Status: "pending", Created: time.Now().UTC()}
	if err := s.persist(r); err != nil {
		return record{}, errStorage
	}
	job := &captureJob{id: r.ID, stop: make(chan string, 1), done: make(chan struct{})}
	s.records[r.ID], s.active = r, job
	audit("created", r)
	go s.run(job, r, expression)
	return r, nil
}

func (s *captureStore) lookup(owner int64, id string) (record, error) {
	r, ok := s.records[id]
	if !ok || r.Owner != owner {
		return record{}, errMissing
	}
	return r, nil
}

func (s *captureStore) list(owner int64) []record {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.expire(time.Now().UTC())
	records := make([]record, 0)
	for _, r := range s.records {
		if r.Owner == owner {
			records = append(records, r)
		}
	}
	sort.Slice(records, func(i, j int) bool { return records[i].Created.After(records[j].Created) })
	return records
}

func (s *captureStore) get(owner int64, id string) (record, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.expire(time.Now().UTC())
	return s.lookup(owner, id)
}

func (s *captureStore) stop(owner int64, id string) (record, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	r, err := s.lookup(owner, id)
	if err != nil {
		return r, err
	}
	if s.active == nil || s.active.id != id || (r.Status != "running" && r.Status != "pending") {
		return r, errConflict
	}
	r.Status = "stopping"
	s.records[id] = r
	s.active.stop <- "user_stop"
	audit("stop_requested", r)
	return r, nil
}

func (s *captureStore) delete(owner int64, id string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	r, err := s.lookup(owner, id)
	if err != nil {
		return err
	}
	if (s.active != nil && s.active.id == id) || s.downloads[id] > 0 {
		return errConflict
	}
	if removeIfPresent(s.root, id+".pcap") != nil || removeIfPresent(s.root, id+".json") != nil {
		return errStorage
	}
	delete(s.records, id)
	audit("deleted", r)
	return nil
}

func (s *captureStore) download(owner int64, full bool, id string) (*os.File, record, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.expire(time.Now().UTC())
	r, err := s.lookup(owner, id)
	if err != nil {
		return nil, r, err
	}
	if !full && (restricted(r.Profile) || r.Interface == "any") {
		return nil, r, errPermission
	}
	if !r.Downloadable || r.Status != "completed" || r.Expires == nil || time.Now().After(*r.Expires) {
		return nil, r, errConflict
	}
	var readers int
	for _, count := range s.downloads {
		readers += count
	}
	if readers >= 2 {
		return nil, r, errConflict
	}
	f, err := s.openRegular(id + ".pcap")
	if err != nil {
		return nil, r, errStorage
	}
	info, err := f.Stat()
	if err != nil || info.Size() != r.Size {
		f.Close()
		return nil, r, errStorage
	}
	s.downloads[id]++
	return f, r, nil
}

func (s *captureStore) releaseDownload(id string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.downloads[id] <= 1 {
		delete(s.downloads, id)
	} else {
		s.downloads[id]--
	}
}

func audit(event string, r record) {
	slog.Info("packet_capture", "event", event, "capture_id", r.ID, "owner_id", r.Owner,
		"status", r.Status, "reason", r.Reason, "size_bytes", r.Size, "packets", r.Packets, "dropped", r.Dropped)
}
