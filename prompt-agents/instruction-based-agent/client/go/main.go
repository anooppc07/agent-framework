// Call a deployed agent through the AI gateway with Microsoft Agent Framework for Go.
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
	"github.com/microsoft/agent-framework-go/agent"
	"github.com/microsoft/agent-framework-go/provider/openaiprovider"
	"github.com/openai/openai-go/v3"
	"github.com/openai/openai-go/v3/option"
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

// newAgent returns the deployed agent as an Agent Framework agent. Its instructions, model and tools live on the server.
func newAgent(s settings, credential azcore.TokenCredential) *agent.Agent {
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
	return openaiprovider.NewResponsesAgent(openai.NewClient(options...), openaiprovider.AgentConfig{
		// The client library requires a model name. The deployed agent decides the model, not the caller.
		Model:  s.agent,
		Config: agent.Config{Name: s.agent},
	})
}

func ask(ctx context.Context, a *agent.Agent, questions []string, stream bool) error {
	session, err := a.CreateSession(ctx)
	if err != nil {
		return err
	}
	for _, question := range questions {
		if stream {
			for update, err := range a.RunText(ctx, question, agent.WithSession(session), agent.Stream(true)) {
				if err != nil {
					return err
				}
				fmt.Print(update)
			}
			fmt.Println()
			continue
		}
		response, err := a.RunText(ctx, question, agent.WithSession(session)).Collect()
		if err != nil {
			return err
		}
		fmt.Println(response)
	}
	return nil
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
	return ask(context.Background(), newAgent(s, credential), flag.Args(), *stream)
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
