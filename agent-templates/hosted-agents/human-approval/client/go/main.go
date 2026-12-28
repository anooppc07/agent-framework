// Give the human-approval agent a task and decide on its draft, through the AI gateway.
//
//	go run . "Write a two-line notice that the service portal will be unavailable on Saturday morning."
//
// The draft is printed. You approve it, ask for a revision, or reject it. Settings come from environment variables (see README.md).
// Sign in with `az login` first. The token is requested for the gateway's agent app and is never printed or stored.
package main

import (
	"bufio"
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/Azure/azure-sdk-for-go/sdk/azcore"
	"github.com/Azure/azure-sdk-for-go/sdk/azcore/policy"
	"github.com/Azure/azure-sdk-for-go/sdk/azidentity"
	"github.com/openai/openai-go/v3"
	"github.com/openai/openai-go/v3/conversations"
	"github.com/openai/openai-go/v3/option"
	"github.com/openai/openai-go/v3/responses"
)

func connect(credential azcore.TokenCredential) (openai.Client, error) {
	gateway, project, appID := os.Getenv("GATEWAY_URL"), os.Getenv("PROJECT"), os.Getenv("AGENTS_APP_ID")
	if gateway == "" || project == "" || appID == "" {
		return openai.Client{}, errors.New("set GATEWAY_URL, PROJECT and AGENTS_APP_ID (see README.md)")
	}
	base := fmt.Sprintf("%s/ai/%s/%s", strings.TrimRight(gateway, "/"), project, cmp.Or(os.Getenv("AGENT_NAME"), "human-approval"))
	return openai.NewClient(
		option.WithBaseURL(base+"/endpoint/protocols/openai/"),
		option.WithQuery("api-version", "v1"),
		option.WithRequestTimeout(180*time.Second),
		option.WithMiddleware(func(r *http.Request, next option.MiddlewareNext) (*http.Response, error) {
			token, err := credential.GetToken(r.Context(), policy.TokenRequestOptions{Scopes: []string{appID + "/.default"}})
			if err != nil {
				return nil, fmt.Errorf("no token for the gateway's agent app: %w", err)
			}
			r.Header.Set("Authorization", "Bearer "+token.Token)
			return next(r)
		}),
	), nil
}

// askReviewer reads the decision from the keyboard and returns it as the agent's JSON.
func askReviewer(keyboard *bufio.Scanner, screen io.Writer) (string, error) {
	read := func(question string) (string, error) {
		_, _ = fmt.Fprint(screen, question)
		if !keyboard.Scan() {
			return "", cmp.Or(keyboard.Err(), io.ErrUnexpectedEOF)
		}
		return strings.TrimSpace(keyboard.Text()), nil
	}
	for {
		action, err := read("approve, revise or reject? ")
		if err != nil {
			return "", err
		}
		decision := map[string]string{"action": strings.ToLower(action)}
		switch decision["action"] {
		case "revise":
			if decision["feedback"], err = read("What should change? "); err != nil {
				return "", err
			}
		case "approve", "reject":
		default:
			continue
		}
		data, err := json.Marshal(decision)
		return string(data), err
	}
}

func review(ctx context.Context, client openai.Client, task string, keyboard *bufio.Scanner, screen io.Writer) error {
	// The pause belongs to a conversation, so the task and the decision are sent in the same one.
	conversation, err := client.Conversations.New(ctx, conversations.ConversationNewParams{})
	if err != nil {
		return err
	}
	input := responses.ResponseNewParamsInputUnion{OfString: openai.String(task)}
	for {
		response, err := client.Responses.New(ctx, responses.ResponseNewParams{
			// The client library requires a model name. The deployed agent decides the model, not the caller.
			Model:        "agent",
			Input:        input,
			Conversation: responses.ResponseNewParamsConversationUnion{OfString: openai.String(conversation.ID)},
		})
		if err != nil {
			return err
		}
		if response.Status != responses.ResponseStatusCompleted {
			return fmt.Errorf("the agent failed: %s", cmp.Or(response.Error.Message, string(response.Status)))
		}
		var pending *responses.ResponseOutputItemUnion
		for i := range response.Output {
			if response.Output[i].Type == "function_call" && response.Output[i].Name == "request_info" {
				pending = &response.Output[i]
			}
		}
		if pending == nil {
			_, err := fmt.Fprintln(screen, response.OutputText())
			return err
		}
		var arguments struct {
			Request struct {
				Draft string `json:"draft"`
				Round int    `json:"round"`
			} `json:"request"`
		}
		if err := json.Unmarshal([]byte(pending.AsFunctionCall().Arguments), &arguments); err != nil {
			return fmt.Errorf("the draft is not readable: %w", err)
		}
		_, _ = fmt.Fprintf(screen, "\n--- Draft, round %d ---\n%s\n---\n", arguments.Request.Round, arguments.Request.Draft)
		decision, err := askReviewer(keyboard, screen)
		if err != nil {
			return err
		}
		input = responses.ResponseNewParamsInputUnion{OfInputItemList: responses.ResponseInputParam{
			{OfFunctionCallOutput: &responses.ResponseInputItemFunctionCallOutputParam{
				CallID: openai.String(pending.CallID),
				Output: responses.ResponseInputItemFunctionCallOutputOutputUnionParam{OfString: openai.String(decision)},
			}},
		}}
	}
}

func run() error {
	if len(os.Args) != 2 {
		return errors.New(`usage: go run . "your task"`)
	}
	credential, err := azidentity.NewDefaultAzureCredential(nil)
	if err != nil {
		return err
	}
	client, err := connect(credential)
	if err != nil {
		return err
	}
	return review(context.Background(), client, os.Args[1], bufio.NewScanner(os.Stdin), os.Stdout)
}

func main() {
	if err := run(); err != nil {
		var refused *openai.Error
		if errors.As(err, &refused) && refused.Response != nil {
			err = fmt.Errorf("the gateway answered HTTP %d (x-correlation-id: %s): %s", refused.StatusCode,
				cmp.Or(refused.Response.Header.Get("x-correlation-id"), "-"), refused.RawJSON())
		}
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
