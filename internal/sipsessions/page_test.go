package sipsessions

import (
	"strings"
	"testing"
)

func TestPageQuery(t *testing.T) {
	first, err := ParseQuery("")
	if err != nil || first != (Query{Limit: DefaultLimit}) {
		t.Fatalf("initial page: %+v, %v", first, err)
	}
	for _, raw := range []string{
		"limit=0", "limit=33", "limit=2&limit=3", "cursor=a&cursor=b", "cursor=%",
		"cursor=a%2Fb", "role=admin", "cursor=" + strings.Repeat("x", maxCursorSize+1),
	} {
		if _, err := ParseQuery(raw); err == nil {
			t.Errorf("invalid page query accepted: %q", raw)
		}
	}
	query := Query{Limit: 32, Cursor: "v1.7_A-2~z"}
	if got, err := ParseQuery(query.Encode()); err != nil || got != query {
		t.Fatalf("round trip: %+v, %v", got, err)
	}
}

func TestPageRejectsMalformedLegsAndAcceptsSparseBuckets(t *testing.T) {
	query := Query{Limit: 1, Cursor: "old"}
	leg := Leg{
		CallKey: "2.1", CallID: "caller@fixture.invalid", Direction: "ingress", State: "early",
		FromURI: "sip:6000@fixture.invalid", ToURI: "sip:7000@fixture.invalid",
	}
	sparse := Page{Version: Version, Legs: []Leg{}, NextCursor: "next"}
	if !sparse.ValidFor(query) || !(&Page{Version: Version, Legs: []Leg{leg}}).ValidFor(query) {
		t.Fatal("valid page rejected")
	}
	if (&Page{Version: Version, Legs: nil}).ValidFor(query) ||
		(&Page{Version: Version, Legs: []Leg{leg, leg}}).ValidFor(query) ||
		(&Page{Version: Version, Legs: []Leg{}, NextCursor: query.Cursor}).ValidFor(query) {
		t.Fatal("malformed page accepted")
	}
	for _, address := range []string{
		"sip:6000:fixture-password@fixture.invalid", "sip:6000\n@fixture.invalid",
		"sips:6000@fixture.invalid?Authorization=fixture", "http://fixture.invalid", "tel:6000:fixture",
	} {
		leg.FromURI = address
		if (&Page{Version: Version, Legs: []Leg{leg}}).ValidFor(query) {
			t.Fatal("leg with credential or control character accepted")
		}
	}
}
