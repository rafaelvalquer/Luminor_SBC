package cdrspool

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func BenchmarkJournalPass(b *testing.B) {
	const node = "fixture-node"
	const records = 128
	lines := make([]string, records)
	for i := range lines {
		lines[i] = fmt.Sprintf("%s|%032x|%064x|opensips|0|cdr.started|1|1728000000|0|0|-|0", node, 1, i+1)
	}
	source := strings.Join(lines, "\n") + "\n"
	root := b.TempDir()
	inbox := filepath.Join(root, "inbox")
	if err := os.Mkdir(inbox, 0750); err != nil {
		b.Fatal(err)
	}
	if err := os.Chmod(inbox, 0750); err != nil {
		b.Fatal(err)
	}
	journal := filepath.Join(inbox, "events")
	if err := os.WriteFile(journal, []byte(source), 0640); err != nil {
		b.Fatal(err)
	}
	if err := os.Chmod(journal, 0640); err != nil {
		b.Fatal(err)
	}
	for _, mode := range []string{"direct", "journal", "journal-batched"} {
		b.Run(mode, func(b *testing.B) {
			b.ReportAllocs()
			b.SetBytes(int64(len(source)))
			for i := 0; i < b.N; i++ {
				b.StopTimer()
				state, err := os.MkdirTemp(root, mode+"-")
				if err != nil {
					b.Fatal(err)
				}
				spool, err := Open(state, Limits{Events: records, Bytes: 1 << 20})
				if err != nil {
					b.Fatal(err)
				}
				b.StartTimer()
				var cursor journalCursor
				switch mode {
				case "journal-batched":
					err = importDecodedJournal(context.Background(), journal, state, node, uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, spool.putBatch, parseJournalLine, true)
				case "journal":
					err = importJournal(context.Background(), journal, state, node, uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, spool.Put)
				default:
					for _, line := range lines {
						event, err := parseJournalLine([]byte(line), node)
						if err != nil {
							b.Fatal(err)
						}
						if err := spool.Put(event); err != nil {
							b.Fatal(err)
						}
					}
				}
				b.StopTimer()
				if err != nil || (mode != "direct" && cursor.Offset != int64(len(source))) {
					b.Fatalf("incomplete pass: cursor = %+v, error = %v", cursor, err)
				}
				usage, err := spool.Usage()
				if err != nil || usage.PendingEvents != records {
					b.Fatalf("spool lost records: usage = %+v, error = %v", usage, err)
				}
				if err := spool.Close(); err != nil {
					b.Fatal(err)
				}
			}
			b.ReportMetric(records, "records/op")
		})
	}
}
