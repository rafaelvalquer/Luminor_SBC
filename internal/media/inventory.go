package media

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strconv"
	"strings"
	"sync"
)

const (
	labSetsEnv = "LUMINOR_LAB_MEDIA_NG_SETS"
	maxLabSets = 8
	// The management API accepts at most 128 KiB from the node agent.
	maxInventoryBytes = 128 << 10
)

// SessionInstance identifies a daemon's contiguous slice in SessionList.Calls.
type SessionInstance struct {
	SetID        uint16 `json:"set_id"`
	Offset       int    `json:"offset"`
	Count        int    `json:"count"`
	Limit        int    `json:"limit"`
	LimitReached bool   `json:"limit_reached"`
}

type labSet struct {
	id   uint16
	port uint16
}

// ConfiguredSessionReader binds an optional lab inventory at startup.
// Invalid lab configuration disables session queries while other agent operations remain available.
func ConfiguredSessionReader() func(context.Context) (SessionList, error) {
	value, enabled := os.LookupEnv(labSetsEnv)
	if !enabled {
		return List
	}
	sets, configErr := parseLabSets(value)
	return func(ctx context.Context) (SessionList, error) {
		if configErr != nil {
			return SessionList{}, configErr
		}
		return listLabSets(ctx, sets)
	}
}

func parseLabSets(value string) ([]labSet, error) {
	if value == "" || strings.Count(value, ",") >= maxLabSets {
		return nil, fmt.Errorf("%s must specify one to %d media sets", labSetsEnv, maxLabSets)
	}
	var sets []labSet
	ids, ports := make(map[uint16]bool), make(map[uint16]bool)
	for index, item := range strings.Split(value, ",") {
		idText, portText, sep := strings.Cut(item, ":")
		id, idErr := strconv.ParseUint(idText, 10, 16)
		port, portErr := strconv.ParseUint(portText, 10, 16)
		if !sep || idErr != nil || portErr != nil || id == 0 || port == 0 {
			return nil, fmt.Errorf("%s entry %d requires a positive set ID and loopback port", labSetsEnv, index+1)
		}
		set := labSet{id: uint16(id), port: uint16(port)}
		if ids[set.id] || ports[set.port] {
			return nil, fmt.Errorf("%s contains a duplicate set ID or port", labSetsEnv)
		}
		ids[set.id], ports[set.port] = true, true
		sets = append(sets, set)
	}
	return sets, nil
}

func listLabSets(ctx context.Context, sets []labSet) (SessionList, error) {
	samples, err := queryLabSets(ctx, sets, func(ctx context.Context, address string) (SessionList, error) {
		reply, err := listAt(ctx, address)
		if err != nil {
			return SessionList{}, err
		}
		if len(reply.Calls) > ListLimit {
			return SessionList{}, errors.New("exceeded session listing limit")
		}
		seen := make(map[string]bool, len(reply.Calls))
		for _, id := range reply.Calls {
			if id == "" || seen[id] {
				return SessionList{}, errors.New("empty or duplicate session ID")
			}
			seen[id] = true
		}
		return reply, nil
	})
	if err != nil {
		return SessionList{}, err
	}

	result := SessionList{Calls: []string{}, Limit: ListLimit * len(sets)}
	for i, sample := range samples {
		result.Instances = append(result.Instances, SessionInstance{
			SetID: sets[i].id, Offset: len(result.Calls), Count: len(sample.Calls),
			Limit: sample.Limit, LimitReached: sample.LimitReached,
		})
		result.Calls = append(result.Calls, sample.Calls...)
		result.LimitReached = result.LimitReached || sample.LimitReached
	}
	encoded, err := json.Marshal(result)
	if err != nil {
		return SessionList{}, err
	}
	if len(encoded)+1 > maxInventoryBytes {
		return SessionList{}, errors.New("media inventory exceeded the agent response limit")
	}
	return result, nil
}

func queryLabSets[T any](ctx context.Context, sets []labSet, query func(context.Context, string) (T, error)) ([]T, error) {
	ctx, cancel := context.WithCancelCause(ctx)
	defer cancel(nil)
	var group sync.WaitGroup
	samples := make([]T, len(sets))
	for i, set := range sets {
		group.Go(func() {
			sample, err := query(ctx, fmt.Sprintf("127.0.0.1:%d", set.port))
			if err != nil {
				cancel(fmt.Errorf("media set %d unavailable: %w", set.id, err))
				return
			}
			samples[i] = sample
		})
	}
	group.Wait()
	if err := context.Cause(ctx); err != nil {
		return nil, err
	}
	return samples, nil
}
