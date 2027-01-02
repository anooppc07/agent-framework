package foundryhost

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// scripted is a stand-in for the model service. It streams one reply for each request and returns the bodies it received.
func scripted(t *testing.T, replies ...[]object) (NewAgent, *[]string) {
	t.Helper()
	var bodies []string
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		bodies = append(bodies, r.URL.Path+" "+r.Header.Get("Authorization")+" "+string(body))
		w.Header().Set("Content-Type", "text/event-stream")
		for _, event := range replies[min(len(bodies), len(replies))-1] {
			data, _ := json.Marshal(event)
			_, _ = fmt.Fprintf(w, "event: %s\ndata: %s\n\n", event["type"], data)
		}
	}))
	t.Cleanup(server.Close)
	before := http.DefaultTransport
	http.DefaultTransport = server.Client().Transport
	t.Cleanup(func() { http.DefaultTransport = before })
	t.Setenv("FOUNDRY_PROJECT_ENDPOINT", server.URL+"/api/projects/test")
	t.Setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "connection/model")
	newAgent, err := Models(fakeCredential{})
	if err != nil {
		t.Fatal(err)
	}
	return newAgent, &bodies
}

func completed(items ...object) object {
	return object{"type": "response.completed", "response": object{"id": "r", "status": "completed", "output": items}}
}

func calls(name, arguments string) object {
	return object{"type": "function_call", "id": "fc", "call_id": "c1", "name": name, "arguments": arguments, "status": "completed"}
}

func delta(text string) object { return object{"type": "response.output_text.delta", "delta": text} }

func answered(text string) object {
	return object{"type": "message", "id": "m", "role": "assistant", "status": "completed", "content": []object{{"type": "output_text", "text": text}}}
}

func lookupTool(run func(lookupInput) (string, error)) Tool {
	return NewTool("lookup", "Looks something up.", []Parameter{{"what", "What to look up."}},
		func(_ context.Context, in lookupInput) (string, error) { return run(in) })
}

var question = []Message{{"user", "q"}}

func TestTheModelGetsItsToolResultsAndItsOwnNotesBack(t *testing.T) {
	newAgent, bodies := scripted(t,
		[]object{delta("One moment. "), completed(object{"type": "reasoning", "id": "rs", "summary": []object{}, "encrypted_content": "NOTES"},
			answered("One moment. "), calls("lookup", `{"what":"x"}`))},
		[]object{delta("It is "), delta("y."), completed(answered("It is y."))})
	var pieces []string
	text, err := newAgent("agent", "INSTRUCTIONS", lookupTool(func(in lookupInput) (string, error) { return in.What + "=y", nil })).
		Run(t.Context(), []Message{{"user", "a"}, {"assistant", "b"}, {"user", "c"}}, func(piece string) { pieces = append(pieces, piece) })
	if err != nil || text != "One moment. It is y." || strings.Join(pieces, "|") != "One moment. |It is |y." {
		t.Fatal(text, pieces, err)
	}
	var second map[string]any
	path, body, _ := strings.Cut((*bodies)[1], " Bearer test ")
	if err := json.Unmarshal([]byte(body), &second); err != nil {
		t.Fatal(err)
	}
	want(t, path, "/api/projects/test/openai/v1/responses")
	want(t, second["instructions"], "INSTRUCTIONS")
	want(t, second["store"], false)
	var input []string
	for _, item := range second["input"].([]any) {
		m := item.(map[string]any)
		for _, field := range []string{"role", "content", "encrypted_content", "name", "output"} {
			if text, ok := m[field].(string); ok {
				input = append(input, text)
			}
		}
	}
	want(t, strings.Join(input, "|"), "user|a|assistant|b|user|c|NOTES|assistant|One moment. |lookup|x=y")
	tool := second["tools"].([]any)[0].(map[string]any)
	want(t, tool["strict"], true)
	want(t, tool["parameters"].(map[string]any)["additionalProperties"], false)
}

func TestTheModelReadsWhyAToolFailedButNotTheError(t *testing.T) {
	works := func(lookupInput) (string, error) { return "fine", nil }
	for _, c := range []struct {
		name, arguments, expected string
		run                       func(lookupInput) (string, error)
	}{
		{"lookup", `{"what":"x"}`, "fine", works},
		{"lookup", `{}`, "Error: The argument what is missing.", works},
		{"lookup", `{"what":null}`, "Error: The argument what is missing.", works},
		{"lookup", `{"what":1}`, "Error: The arguments must be a JSON object of strings.", works},
		{"lookup", ``, "Error: The arguments must be a JSON object of strings.", works},
		{"lookup", `{"what":"x","other":"y"}`, "Error: Only these arguments are allowed: what.", works},
		{"delete", `{"what":"x"}`, "Error: there is no such tool.", works},
		{"lookup", `{"what":"x"}`, "Error: the tool failed.", func(lookupInput) (string, error) { return "", errors.New("SECRET") }},
		{"lookup", `{"what":"x"}`, "Error: the tool failed.", func(lookupInput) (string, error) { panic("SECRET") }},
	} {
		newAgent, bodies := scripted(t, []object{completed(calls(c.name, c.arguments))}, []object{completed(answered("done"))})
		text, err := newAgent("agent", "", lookupTool(c.run)).Run(t.Context(), question, func(string) {})
		if err != nil || text != "done" || !strings.Contains((*bodies)[1], `"output":"`+c.expected+`"`) || strings.Contains((*bodies)[1], "SECRET") {
			t.Errorf("%s(%s): %q, %v: %s", c.name, c.arguments, text, err, (*bodies)[1])
		}
	}
}

func TestARunWithoutAnAnswerIsAnError(t *testing.T) {
	stopped := object{"status": "incomplete", "incomplete_details": object{"reason": "content_filter"}}
	for expected, events := range map[string][]object{
		"without an answer": {completed(calls("lookup", `{"what":"x"}`))}, // for ever
		"stopped early":     {delta("half"), {"type": "response.incomplete", "response": stopped}},
		"model failed":      {{"type": "response.failed", "response": object{"status": "failed", "error": object{"code": "server_error"}}}},
		"cut off":           {delta("half")},
	} {
		newAgent, bodies := scripted(t, events)
		_, err := newAgent("agent", "", lookupTool(func(lookupInput) (string, error) { return "", nil })).Run(t.Context(), question, func(string) {})
		if err == nil || !strings.Contains(err.Error(), expected) || len(*bodies) > mostModelCalls {
			t.Errorf("%s: %v after %d calls", expected, err, len(*bodies))
		}
	}
}

func TestTheTokenIsOnlySentEncrypted(t *testing.T) {
	t.Setenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "connection/model")
	for _, endpoint := range []string{"", "http://foundry.example/api/projects/p"} {
		t.Setenv("FOUNDRY_PROJECT_ENDPOINT", endpoint)
		if _, err := Models(fakeCredential{}); err == nil {
			t.Error(endpoint)
		}
	}
}
