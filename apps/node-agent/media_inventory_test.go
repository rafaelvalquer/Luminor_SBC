package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestInvalidMediaLayoutFailsOnlyInventory(t *testing.T) {
	t.Setenv("LUMINOR_LAB_MEDIA_NG_SETS", "")
	h := handler()
	for path, want := range map[string]int{
		"/v1/media/sessions":               http.StatusServiceUnavailable,
		"/v1/system/collection/statistics": http.StatusOK,
	} {
		res := httptest.NewRecorder()
		h.ServeHTTP(res, httptest.NewRequest(http.MethodGet, path, nil))
		if res.Code != want || res.Header().Get("Cache-Control") != "no-store" {
			t.Fatalf("%s = %d, body %s", path, res.Code, res.Body)
		}
		if want == http.StatusServiceUnavailable && res.Body.String() != "{\"error\":\"media query unavailable\"}\n" {
			t.Fatalf("unexpected inventory failure: %s", res.Body)
		}
	}
}
