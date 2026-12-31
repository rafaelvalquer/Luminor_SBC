package sipsessions

import (
	"encoding/json"
	"errors"
	"net/url"
	"strconv"
	"strings"
	"unicode"
)

const (
	Version       = 1
	Capability    = "read-only-v1"
	DefaultLimit  = 16
	MaxLimit      = 32
	MaxPageBytes  = 96 << 10
	ResourcePath  = "sip/sessions"
	AgentPath     = "/v1/" + ResourcePath
	APIPath       = "/api/v1/" + ResourcePath
	Permission    = "siptrace:read"
	maxCursorSize = 192
)

var ErrInvalidQuery = errors.New("invalid SIP inventory page query")

type Query struct {
	Limit  int
	Cursor string
}

func ParseQuery(raw string) (Query, error) {
	if len(raw) > 3*maxCursorSize+32 {
		return Query{}, ErrInvalidQuery
	}
	values, err := url.ParseQuery(raw)
	if err != nil {
		return Query{}, ErrInvalidQuery
	}
	query := Query{Limit: DefaultLimit}
	for name, entries := range values {
		if len(entries) != 1 {
			return Query{}, ErrInvalidQuery
		}
		switch name {
		case "limit":
			number, err := strconv.ParseUint(entries[0], 10, 8)
			if err != nil {
				return Query{}, ErrInvalidQuery
			}
			query.Limit = int(number)
		case "cursor":
			query.Cursor = entries[0]
		default:
			return Query{}, ErrInvalidQuery
		}
	}
	return query, query.Validate()
}

func (q Query) Validate() error {
	if q.Limit < 1 || q.Limit > MaxLimit || !validCursor(q.Cursor) {
		return ErrInvalidQuery
	}
	return nil
}

func (q Query) Encode() string {
	values := url.Values{"limit": {strconv.Itoa(q.Limit)}}
	if q.Cursor != "" {
		values.Set("cursor", q.Cursor)
	}
	return values.Encode()
}

func validCursor(value string) bool {
	if len(value) > maxCursorSize {
		return false
	}
	return strings.IndexFunc(value, func(c rune) bool {
		return !(c >= '0' && c <= '9' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || strings.ContainsRune("._~-", c))
	}) == -1
}

type Page struct {
	Version    int    `json:"version"`
	Legs       []Leg  `json:"legs"`
	NextCursor string `json:"next_cursor"`
}

func (p *Page) UnmarshalJSON(data []byte) error {
	type pageFields Page
	var decoded struct {
		pageFields
		Cursor *string `json:"next_cursor"`
	}
	if err := json.Unmarshal(data, &decoded); err != nil {
		return err
	}
	if decoded.Cursor == nil {
		return errors.New("missing SIP inventory next cursor")
	}
	*p = Page(decoded.pageFields)
	p.NextCursor = *decoded.Cursor
	return nil
}

type Leg struct {
	CallKey    string  `json:"call_key"`
	CallID     string  `json:"call_id"`
	Direction  string  `json:"direction"`
	FromTag    string  `json:"from_tag"`
	ToTag      string  `json:"to_tag"`
	State      string  `json:"state"`
	FromURI    string  `json:"from_uri"`
	ToURI      string  `json:"to_uri"`
	TargetURI  string  `json:"target_uri,omitempty"`
	Route      string  `json:"route,omitempty"`
	AgeSeconds *uint64 `json:"age_seconds"`
}

func (p Page) ValidFor(q Query) bool {
	if p.Version != Version || p.Legs == nil || len(p.Legs) > q.Limit || !validCursor(p.NextCursor) ||
		p.NextCursor != "" && p.NextCursor == q.Cursor {
		return false
	}
	for _, leg := range p.Legs {
		if !leg.valid() {
			return false
		}
	}
	return true
}

func (l Leg) valid() bool {
	if l.Direction != "ingress" && l.Direction != "egress" {
		return false
	}
	switch l.State {
	case "early", "confirmed", "terminating", "unknown":
	default:
		return false
	}
	return l.CallKey != "" && l.CallID != "" && l.FromURI != "" && l.ToURI != "" &&
		validText(l.CallKey, 192) && validText(l.CallID, 512) &&
		validText(l.FromTag, 256) && validText(l.ToTag, 256) && validText(l.Route, 192) &&
		validURI(l.FromURI) && validURI(l.ToURI) && validURI(l.TargetURI)
}

func validText(value string, limit int) bool {
	return len(value) <= limit && strings.IndexFunc(value, unicode.IsControl) == -1
}

func validURI(value string) bool {
	if value == "" {
		return true
	}
	if !validText(value, 1024) || strings.ContainsRune(value, '?') {
		return false
	}
	// A SIP URI can contain a password in the userinfo. Neither the API nor
	// the terminal should publish a credential if a producer includes one.
	scheme, address, ok := strings.Cut(value, ":")
	if !ok || address == "" {
		return false
	}
	switch strings.ToLower(scheme) {
	case "sip", "sips":
		if userinfo, _, hasUserinfo := strings.Cut(address, "@"); hasUserinfo && strings.ContainsRune(userinfo, ':') {
			return false
		}
	case "tel":
		if strings.ContainsAny(address, "@:") {
			return false
		}
	default:
		return false
	}
	return true
}
