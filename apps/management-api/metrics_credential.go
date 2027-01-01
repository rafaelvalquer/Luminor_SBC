package main

import (
	"bytes"
	"crypto/sha256"
	"crypto/subtle"
	"errors"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
)

const metricsTokenPrefix = "luminor-metrics-"
const systemMetricsTokenPrefix = "luminor-system-metrics-"
const sipMetricsTokenPrefix = "luminor-sip-metrics-"
const collectionMetricsTokenPrefix = "luminor-collection-metrics-"
const cdrMetricsTokenPrefix = "luminor-cdr-metrics-"

type scrapeCredentials struct {
	media, system, sip, collection *metricsCredential
	cdr                            cdrMetricsScraper
	overview                       *overviewHistory
}

type metricsCredential struct {
	digest [sha256.Size]byte
	length int
}

func loadMetricsCredential(directory, filename, prefix string) (*metricsCredential, error) {
	if directory == "" {
		return nil, nil
	}
	file, err := os.Open(filepath.Join(directory, filename))
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	defer file.Close()
	length := len(prefix) + 64
	data, err := io.ReadAll(io.LimitReader(file, int64(length+3)))
	defer clear(data)
	if err != nil {
		return nil, err
	}
	token := bytes.TrimSuffix(data, []byte("\n"))
	if len(token) != len(data) {
		token = bytes.TrimSuffix(token, []byte("\r"))
	}
	if len(token) != length || !bytes.HasPrefix(token, []byte(prefix)) {
		return nil, errors.New("invalid metrics token format")
	}
	for _, digit := range token[len(prefix):] {
		if !(digit >= '0' && digit <= '9') && !(digit >= 'a' && digit <= 'f') {
			return nil, errors.New("invalid metrics token format")
		}
	}
	return &metricsCredential{digest: sha256.Sum256(token), length: length}, nil
}

func (credential *metricsCredential) allowScrape(scrape, session http.Handler) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if token := bearerToken(r); credential != nil && len(token) == credential.length {
			digest := sha256.Sum256([]byte(token))
			if subtle.ConstantTimeCompare(digest[:], credential.digest[:]) == 1 {
				scrape.ServeHTTP(w, r)
				return
			}
		}
		session.ServeHTTP(w, r)
	}
}
