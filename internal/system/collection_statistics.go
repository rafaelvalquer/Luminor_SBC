package system

import (
	"encoding/json"
	"errors"
)

// CollectionCounts contains completed sampling attempts since the agent started.
type CollectionCounts struct {
	Attempts uint64 `json:"attempts"`
	Failures uint64 `json:"failures"`
}

func (counts *CollectionCounts) UnmarshalJSON(data []byte) error {
	var wire struct {
		Attempts *uint64 `json:"attempts"`
		Failures *uint64 `json:"failures"`
	}
	if err := json.Unmarshal(data, &wire); err != nil {
		return err
	}
	if wire.Attempts == nil || wire.Failures == nil || *wire.Failures > *wire.Attempts {
		return errors.New("invalid collection counts")
	}
	*counts = CollectionCounts{Attempts: *wire.Attempts, Failures: *wire.Failures}
	return nil
}

type CollectionStatistics struct {
	Media *CollectionCounts `json:"media"`
	Linux *CollectionCounts `json:"linux"`
	SIP   *CollectionCounts `json:"sip,omitempty"`
}
