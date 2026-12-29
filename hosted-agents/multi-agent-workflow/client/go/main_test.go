package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/Azure/azure-sdk-for-go/sdk/azcore"
	"github.com/Azure/azure-sdk-for-go/sdk/azcore/policy"
)

type fakeCredential struct{}

func (fakeCredential) GetToken(_ context.Context, o policy.TokenRequestOptions) (azcore.AccessToken, error) {
	return azcore.AccessToken{Token: "token-for-" + o.Scopes[0], ExpiresOn: time.Now().Add(time.Hour)}, nil
}

// The request goes to the agent's own gateway path, with a token for the agent app, and a second question continues
// the first one's conversation.
func TestCallsTheAgentThroughTheGateway(t *testing.T) {
	wantPath, wantQuery := "/ai/my-project/my-agent/openai/v1/responses", ""
	if agentKind == "hosted" {
		wantPath, wantQuery = "/ai/my-project/my-agent/endpoint/protocols/openai/responses", "api-version=v1"
	}
	var bodies []map[string]any
	gateway := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != wantPath || r.URL.RawQuery != wantQuery {
			t.Errorf("called %s?%s, want %s?%s", r.URL.Path, r.URL.RawQuery, wantPath, wantQuery)
		}
		if got := r.Header.Get("Authorization"); got != "Bearer token-for-app-id/.default" {
			t.Errorf("Authorization is %q", got)
		}
		raw, _ := io.ReadAll(r.Body)
		var body map[string]any
		if err := json.Unmarshal(raw, &body); err != nil {
			t.Error(err)
		}
		bodies = append(bodies, body)
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"id":"resp_1","object":"response","status":"completed","model":"m","output":[{"type":"message","id":"msg_1","role":"assistant","status":"completed","content":[{"type":"output_text","text":"OK","annotations":[]}]}]}`)
	}))
	defer gateway.Close()

	a := newAgent(settings{gatewayURL: gateway.URL, project: "my-project", agent: "my-agent", appID: "app-id"}, fakeCredential{})
	if err := ask(context.Background(), a, []string{"first", "second"}, false); err != nil {
		t.Fatal(err)
	}
	if len(bodies) != 2 || bodies[1]["previous_response_id"] != "resp_1" {
		t.Fatalf("the second question did not continue the conversation: %v", bodies)
	}
}
