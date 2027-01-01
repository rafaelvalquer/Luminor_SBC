//go:build linux

package cdrspool

import (
	"errors"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
)

func TestReceivedNumbersInEVIAndJournal(t *testing.T) {
	datagram := strings.Replace(eviFixture(1), "udp:127.0.0.20:5060", "numbers-v1:+551140000102:007000", 1)
	start, err := parseEVINotification([]byte(datagram), "sbc-a")
	if err != nil || start.OriginNumber != "+551140000102" || start.DestinationNumber != "007000" {
		t.Fatal("missing normalized numbers from the logical start")
	}
	body := strings.Join([]string{"sbc-a", strings.Repeat("ab", 16), strings.Repeat("c", 64), strings.Repeat("d", 64),
		"42", "cdr.started", "1", "1796550000", "100", "0", "numbers-v1:+551140000102:007000", "0"}, "|")
	replayed, err := parseJournalLine([]byte(body), "sbc-a")
	if err != nil || replayed.Identity != start.Identity || replayed.OriginNumber != start.OriginNumber ||
		replayed.DestinationNumber != start.DestinationNumber || string(replayed.CDR) != string(start.CDR) {
		t.Fatal("EVI and journal disagree on call start")
	}
	for _, invalid := range []string{
		strings.Replace(eviFixture(2), "udp:127.0.0.20:5060", "numbers-v1:11:22", 1),
		strings.Replace(eviFixture(1), "udp:127.0.0.20:5060", "numbers-v1:anonymous:22", 1),
		strings.Replace(eviFixture(1), "udp:127.0.0.20:5060", "numbers-v1:12:1:2", 1),
	} {
		record, err := parseEVINotification([]byte(invalid), "sbc-a")
		if err != nil || record.OriginNumber != "" || record.DestinationNumber != "" {
			t.Fatal("unexpected numbers or base CDR discarded")
		}
	}
}

func TestPostgresNumbersPreserveLegacyEventReplay(t *testing.T) {
	ctx, pool, schema := postgresExample(t)
	milestones := pgx.Identifier{schema, "cdr_milestone"}.Sanitize()
	if _, err := pool.Exec(ctx, "ALTER TABLE "+milestones+" ADD COLUMN origin_number text, ADD COLUMN destination_number text"); err != nil {
		t.Fatal(err)
	}
	sink := PostgresSink(pool, schema)
	legacy, err := parseEVINotification([]byte(eviFixture(1)), "sbc-a")
	if err != nil {
		t.Fatal(err)
	}
	tagged := legacy
	tagged.OriginNumber, tagged.DestinationNumber = "+550001", "0002"
	for _, event := range []Event{legacy, tagged, legacy, tagged} {
		if err := sink(ctx, event); err != nil {
			t.Fatal(err)
		}
	}
	expectPostgresEvents(t, ctx, pool, schema, legacy)
	var origin, destination string
	if err := pool.QueryRow(ctx, "SELECT origin_number,destination_number FROM "+milestones).Scan(&origin, &destination); err != nil ||
		origin != tagged.OriginNumber || destination != tagged.DestinationNumber {
		t.Fatal("projection omitted or replaced the received pair")
	}
	tagged.OriginNumber = "+559999"
	if err := sink(ctx, tagged); !errors.Is(err, ErrConflict) {
		t.Fatalf("different metadata for the same observation was accepted: %v", err)
	}
}
