package main

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/Azure/azure-sdk-for-go/sdk/azcore"
	"github.com/Azure/azure-sdk-for-go/sdk/azcore/policy"
)

type fakeCredential struct{}

func (fakeCredential) GetToken(_ context.Context, o policy.TokenRequestOptions) (azcore.AccessToken, error) {
	return azcore.AccessToken{Token: "token-for-" + o.Scopes[0], ExpiresOn: time.Now().Add(time.Hour)}, nil
}

func TestInvoke(t *testing.T) {
	gateway := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.String() != "/ai/my-project/my-agent/endpoint/protocols/invocations?api-version=v1" || r.Header.Get("Authorization") != "Bearer token-for-app/.default" {
			t.Error(r.URL, r.Header)
		}
		switch body, _ := io.ReadAll(r.Body); string(body) {
		case `{"input":"q","stream":false}`:
			_, _ = io.WriteString(w, `{"output":"OK"}`)
		case `{"input":"q","stream":true}`:
			_, _ = io.WriteString(w, "data: {\"type\":\"delta\",\"text\":\"O\"}\n\ndata: {\"type\":\"delta\",\"text\":\"K\"}\n\ndata: {\"type\":\"done\"}\n\n")
		default:
			w.WriteHeader(http.StatusForbidden)
			_, _ = io.WriteString(w, `{"error":{"code":"AGENT_NOT_ALLOWED"}}`)
		}
	}))
	defer gateway.Close()
	t.Setenv("GATEWAY_URL", gateway.URL)
	t.Setenv("PROJECT", "my-project")
	t.Setenv("AGENTS_APP_ID", "app")
	t.Setenv("AGENT_NAME", "my-agent")
	for _, stream := range []bool{false, true} {
		var screen strings.Builder
		if err := invoke(t.Context(), fakeCredential{}, "q", stream, &screen); err != nil || screen.String() != "OK\n" {
			t.Error(stream, screen.String(), err)
		}
	}
	if err := invoke(t.Context(), fakeCredential{}, "other", false, io.Discard); err == nil || !strings.Contains(err.Error(), "AGENT_NOT_ALLOWED") {
		t.Error(err)
	}
}
