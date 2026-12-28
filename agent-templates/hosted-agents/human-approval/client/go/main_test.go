package main

import (
	"bufio"
	"context"
	"encoding/json"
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

// The reviewer asks for one revision and then approves. Both decisions go to the conversation of the task.
func TestReviseThenApprove(t *testing.T) {
	const base = "/ai/my-project/my-agent/endpoint/protocols/openai"
	var inputs []string
	pause := func(call string, draft string) string {
		return `{"id":"r","object":"response","status":"completed","output":[{"type":"function_call","id":"f","name":"request_info","call_id":"` + call +
			`","arguments":"{\"request\":{\"draft\":\"` + draft + `\",\"round\":1}}"}]}`
	}
	gateway := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RawQuery != "api-version=v1" || r.Header.Get("Authorization") != "Bearer token-for-app/.default" {
			t.Error(r.URL, r.Header)
		}
		w.Header().Set("Content-Type", "application/json")
		if r.URL.Path == base+"/conversations" {
			_, _ = io.WriteString(w, `{"id":"conv_1","object":"conversation"}`)
			return
		}
		var body struct {
			Conversation string
			Input        json.RawMessage
		}
		raw, _ := io.ReadAll(r.Body)
		if err := json.Unmarshal(raw, &body); err != nil || body.Conversation != "conv_1" || r.URL.Path != base+"/responses" {
			t.Error(err, r.URL.Path, string(raw))
		}
		inputs = append(inputs, string(body.Input))
		_, _ = io.WriteString(w, []string{pause("c1", "ONE"), pause("c2", "TWO"),
			`{"id":"r","object":"response","status":"completed","output":[{"type":"message","id":"m","role":"assistant","content":[{"type":"output_text","text":"TWO"}]}]}`}[len(inputs)-1])
	}))
	defer gateway.Close()
	t.Setenv("GATEWAY_URL", gateway.URL)
	t.Setenv("PROJECT", "my-project")
	t.Setenv("AGENTS_APP_ID", "app")
	t.Setenv("AGENT_NAME", "my-agent")
	client, err := connect(fakeCredential{})
	if err != nil {
		t.Fatal(err)
	}
	var screen strings.Builder
	keyboard := bufio.NewScanner(strings.NewReader("maybe\nrevise\nshorter\napprove\n"))
	if err := review(t.Context(), client, "task", keyboard, &screen); err != nil {
		t.Fatal(err)
	}
	if !strings.HasSuffix(screen.String(), "TWO\n") || len(inputs) != 3 || !strings.Contains(inputs[1], `shorter`) || !strings.Contains(inputs[2], `"c2"`) || !strings.Contains(inputs[2], "approve") {
		t.Error(screen.String(), inputs)
	}
}
