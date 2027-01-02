package main

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestConsoleRoutePriority(t *testing.T) {
	base := []byte(`{"routing_v2":{"routes":[{"id":"existing","priority":150}]}}`)
	for _, tc := range []struct {
		id, priority string
		valid        bool
	}{
		{"new", "0", true}, {"new", "51", true}, {"new", "99", true},
		{"new", "-1", false}, {"new", "100", false}, {"new", "150", false},
		{"new", "3.5", false}, {"new", `"5"`, false},
		{"existing", "150", true}, {"existing", "151", false}, {"existing", "99", true},
	} {
		t.Run(tc.id+"/"+tc.priority, func(t *testing.T) {
			d := json.NewDecoder(strings.NewReader(`{"routing_v2":{"routes":[{"id":"` + tc.id + `","priority":` + tc.priority + `}]}}`))
			d.UseNumber()
			var profile map[string]any
			if err := d.Decode(&profile); err != nil {
				t.Fatal(err)
			}
			diagnostic := invalidRoutePriority(profile, base)
			if (diagnostic == nil) != tc.valid {
				t.Fatalf("valid = %t, diagnostic = %+v", tc.valid, diagnostic)
			}
			if diagnostic != nil && diagnostic.Field != "routing_v2.routes[0].priority" {
				t.Fatalf("unexpected diagnostic: %+v", diagnostic)
			}
		})
	}
}
