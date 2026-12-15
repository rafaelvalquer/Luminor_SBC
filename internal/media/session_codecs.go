package media

import (
	"context"
	"encoding/json"
	"errors"
	"maps"
	"regexp"
	"slices"
	"strings"
	"unicode"
)

type SessionAudioCodec struct {
	Leg        int     `json:"leg"`
	MediaIndex int     `json:"media_index"`
	Codec      *string `json:"codec"`
}

var formatName = regexp.MustCompile(`^[A-Za-z0-9_.+-]+(/[0-9]+){0,2}$`)

func ValidCallID(id string) bool {
	return len(id) > 0 && len(id) <= 256 && !strings.ContainsFunc(id, func(r rune) bool {
		return !unicode.IsPrint(r) || unicode.IsSpace(r) || r == unicode.ReplacementChar
	})
}

// SessionAudioCodecs samples the predominant incoming RTP format picked by NG for one session.
func SessionAudioCodecs(ctx context.Context, callID string) ([]SessionAudioCodec, error) {
	if !ValidCallID(callID) {
		return nil, errors.New("invalid media session identifier")
	}
	reply, err := exchange(ctx, controlAddress, "ok", ngRequest{Command: "query", CallID: callID})
	if err != nil {
		return nil, err
	}
	return decodeSessionAudioCodecs(reply.Tags)
}

func decodeSessionAudioCodecs(tags json.RawMessage) ([]SessionAudioCodec, error) {
	var legs map[string]struct {
		Medias []struct {
			Index int    `json:"index"`
			Type  string `json:"type"`
			Codec string `json:"codec"`
		} `json:"medias"`
	}
	if err := json.Unmarshal(tags, &legs); err != nil || len(legs) == 0 || len(legs) > 32 {
		return nil, errors.New("invalid RTPengine media legs")
	}
	rows := make([]SessionAudioCodec, 0)
	for position, tag := range slices.Sorted(maps.Keys(legs)) {
		for _, item := range legs[tag].Medias {
			if item.Type != "audio" {
				continue
			}
			if item.Index <= 0 || len(rows) >= 64 {
				return nil, errors.New("invalid or oversized RTPengine media sample")
			}
			row := SessionAudioCodec{Leg: position + 1, MediaIndex: item.Index}
			if len(item.Codec) <= 64 && formatName.MatchString(item.Codec) {
				row.Codec = &item.Codec
			}
			rows = append(rows, row)
		}
	}
	return rows, nil
}
