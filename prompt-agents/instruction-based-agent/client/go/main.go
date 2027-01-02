// Call a deployed agent through the AI gateway.
//
//	go run . "What are the support hours?"
//	go run . -stream "What are the support hours?" "And for urgent requests?"
//
// Several questions in one command are one conversation. Settings come from environment variables (see README.md).
// Sign in with `az login` first. The token is requested for the gateway's agent app and is never printed or stored.
package main

import (
	"cmp"
	"context"
	"errors"
	"flag"
	"fmt"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/Azure/azure-sdk-for-go/sdk/azcore"
	"github.com/Azure/azure-sdk-for-go/sdk/azcore/policy"
	"github.com/Azure/azure-sdk-for-go/sdk/azidentity"
	"github.com/openai/openai-go/v3"
	"github.com/openai/openai-go/v3/option"
	"github.com/openai/openai-go/v3/responses"
)

const (
	agentName = "instruction-based-agent"
	agentKind = "prompt" // prompt or hosted: the gateway path differs
)

type settings struct {
	gatewayURL, project, agent, appID string
}

func loadSettings() (settings, error) {
	s := settings{
		gatewayURL: strings.TrimRight(strings.TrimSpace(os.Getenv("GATEWAY_URL")), "/"),
		project:    strings.TrimSpace(os.Getenv("PROJECT")),
		agent:      cmp.Or(strings.TrimSpace(os.Getenv("AGENT_NAME")), agentName),
		appID:      strings.TrimSpace(os.Getenv("AGENTS_APP_ID")),
	}
	if s.gatewayURL == "" || s.project == "" || s.appID == "" {
		return s, errors.New("set GATEWAY_URL, PROJECT and AGENTS_APP_ID (see README.md)")
	}
	return s, nil
}

// connect returns a client for the deployed agent. Its instructions, model and tools live on the server.
func connect(s settings, credential azcore.TokenCredential) openai.Client {
	base := fmt.Sprintf("%s/ai/%s/%s", s.gatewayURL, s.project, s.agent)
	options := []option.RequestOption{
		option.WithRequestTimeout(180 * time.Second),
		// azidentity caches the token and renews it before it expires.
		option.WithMiddleware(func(r *http.Request, next option.MiddlewareNext) (*http.Response, error) {
			token, err := credential.GetToken(r.Context(), policy.TokenRequestOptions{Scopes: []string{s.appID + "/.default"}})
			if err != nil {
				return nil, fmt.Errorf("no token for the gateway's agent app: %w", err)
			}
			r.Header.Set("Authorization", "Bearer "+token.Token)
			return next(r)
		}),
	}
	if agentKind == "hosted" {
		options = append(options, option.WithBaseURL(base+"/endpoint/protocols/openai/"), option.WithQuery("api-version", "v1"))
	} else {
		options = append(options, option.WithBaseURL(base+"/openai/v1/"))
	}
	return openai.NewClient(options...)
}

// ask sends the questions as one conversation and prints each answer.
func ask(ctx context.Context, client openai.Client, agent string, questions []string, stream bool) error {
	previous := "" // the last answer's ID: the next question continues from it
	for _, question := range questions {
		params := responses.ResponseNewParams{
			// The client library requires a model name. The deployed agent decides the model, not the caller.
			Model: agent,
			Input: responses.ResponseNewParamsInputUnion{OfString: openai.String(question)},
		}
		if previous != "" {
			params.PreviousResponseID = openai.String(previous)
		}
		answer, err := send(ctx, client, params, stream)
		if err != nil {
			return err
		}
		if answer.Status != responses.ResponseStatusCompleted {
			return fmt.Errorf("the agent did not finish its answer: %s %s", answer.Status, answer.Error.Message)
		}
		if !stream {
			fmt.Print(answer.OutputText())
		}
		fmt.Println()
		previous = answer.ID
	}
	return nil
}

func send(ctx context.Context, client openai.Client, params responses.ResponseNewParams, stream bool) (*responses.Response, error) {
	if !stream {
		return client.Responses.New(ctx, params)
	}
	events := client.Responses.NewStreaming(ctx, params)
	defer func() { _ = events.Close() }()
	for events.Next() {
		switch event := events.Current(); event.Type {
		case "response.output_text.delta":
			fmt.Print(event.Delta)
		case "response.completed", "response.failed", "response.incomplete":
			return &event.Response, nil
		case "error":
			return nil, fmt.Errorf("the agent failed: %s", event.Message)
		}
	}
	return nil, cmp.Or(events.Err(), errors.New("the answer was cut off"))
}

func run() error {
	stream := flag.Bool("stream", false, "print the answer as it arrives")
	flag.Parse()
	if flag.NArg() == 0 {
		return errors.New(`usage: go run . [-stream] "question" ["next question" ...]`)
	}
	s, err := loadSettings()
	if err != nil {
		return err
	}
	credential, err := azidentity.NewDefaultAzureCredential(nil)
	if err != nil {
		return err
	}
	return ask(context.Background(), connect(s, credential), s.agent, flag.Args(), *stream)
}

func main() {
	err := run()
	if err == nil {
		return
	}
	var refused *openai.Error
	if errors.As(err, &refused) && refused.Response != nil {
		fmt.Fprintf(os.Stderr, "The gateway answered HTTP %d (x-correlation-id: %s): %s\n", refused.StatusCode,
			cmp.Or(refused.Response.Header.Get("x-correlation-id"), "-"), refused.RawJSON())
	} else {
		fmt.Fprintln(os.Stderr, err)
	}
	os.Exit(1)
}
