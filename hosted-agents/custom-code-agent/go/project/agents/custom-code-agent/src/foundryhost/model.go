package foundryhost

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"os"
	"strings"

	"github.com/Azure/azure-sdk-for-go/sdk/azcore"
	"github.com/Azure/azure-sdk-for-go/sdk/azcore/policy"
	"github.com/Azure/azure-sdk-for-go/sdk/azidentity"
	"github.com/openai/openai-go/v3"
	"github.com/openai/openai-go/v3/option"
	api "github.com/openai/openai-go/v3/responses"
)

const foundryScope = "https://ai.azure.com/.default"

// reasoning is the model's own notes on a step. They are encrypted: only the model service can read them.
type reasoning struct{ id, encrypted string }

// foundryModel calls a model of the Foundry project with the Responses API.
type foundryModel struct {
	client openai.Client
	name   string
}

// Models returns a NewAgent for the project's model. The model is "<connection>/<model>", so every call goes through the AI gateway.
func Models(credential azcore.TokenCredential) (NewAgent, error) {
	endpoint, model := os.Getenv("FOUNDRY_PROJECT_ENDPOINT"), os.Getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME")
	if !strings.HasPrefix(endpoint, "https://") { // the token is never sent unencrypted
		return nil, errors.New("FOUNDRY_PROJECT_ENDPOINT is not an https:// address (Foundry sets it in the hosted container)")
	}
	if model == "" {
		return nil, errors.New("AZURE_AI_MODEL_DEPLOYMENT_NAME is not set (the pipeline sets it from agent.yaml `model`)")
	}
	return AgentsOn(&foundryModel{name: model, client: openai.NewClient(
		option.WithBaseURL(strings.TrimRight(endpoint, "/")+"/openai/v1/"),
		option.WithMiddleware(func(r *http.Request, next option.MiddlewareNext) (*http.Response, error) {
			// azidentity caches the token and renews it before it expires.
			token, err := credential.GetToken(r.Context(), policy.TokenRequestOptions{Scopes: []string{foundryScope}})
			if err != nil {
				return nil, fmt.Errorf("no token for Foundry: %w", err)
			}
			r.Header.Set("Authorization", "Bearer "+token.Token)
			ForwardCallID(r.Context(), r.Header)
			ForwardTrace(r.Context(), r.Header)
			return next(r)
		}),
	)}), nil
}

// Credential is the agent's own identity in Foundry, and your `az login` on your machine.
func Credential() (azcore.TokenCredential, error) { return azidentity.NewDefaultAzureCredential(nil) }

// Ask implements Model.
func (m *foundryModel) Ask(ctx context.Context, request Request, say func(string)) (Reply, error) {
	stream := m.client.Responses.NewStreaming(ctx, m.params(request))
	defer func() { _ = stream.Close() }()
	said := false
	for stream.Next() {
		switch event := stream.Current(); event.Type {
		case "response.output_text.delta", "response.refusal.delta": // a refusal is the answer too
			said = true
			say(event.Delta)
		case "response.completed":
			reply := readReply(event.Response)
			if !said && reply.Text != "" { // the service sent the text in one piece
				say(reply.Text)
			}
			return reply, nil
		case "response.incomplete":
			return Reply{}, RunError("the model stopped early: " + event.Response.IncompleteDetails.Reason)
		case "response.failed":
			return Reply{}, RunError("the model failed: " + string(event.Response.Error.Code))
		case "error":
			return Reply{}, RunError("the model failed: " + event.Code)
		}
	}
	if err := stream.Err(); err != nil {
		return Reply{}, err
	}
	return Reply{}, RunError("the model's answer was cut off")
}

func (m *foundryModel) params(request Request) api.ResponseNewParams {
	var input api.ResponseInputParam
	for _, message := range request.Messages {
		input = append(input, api.ResponseInputItemParamOfMessage(message.Text, api.EasyInputMessageRole(message.Role)))
	}
	for _, step := range request.Steps {
		for _, notes := range step.Reply.reasoning {
			input = append(input, api.ResponseInputItemUnionParam{OfReasoning: &api.ResponseReasoningItemParam{
				ID: notes.id, Summary: []api.ResponseReasoningItemSummaryParam{}, EncryptedContent: openai.String(notes.encrypted)}})
		}
		if step.Reply.Text != "" {
			input = append(input, api.ResponseInputItemParamOfMessage(step.Reply.Text, api.EasyInputMessageRoleAssistant))
		}
		for _, call := range step.Reply.Calls {
			input = append(input, api.ResponseInputItemParamOfFunctionCall(call.Arguments, call.ID, call.Name))
		}
		for i, result := range step.Results {
			input = append(input, api.ResponseInputItemUnionParam{OfFunctionCallOutput: &api.ResponseInputItemFunctionCallOutputParam{
				CallID: openai.String(step.Reply.Calls[i].ID),
				Output: api.ResponseInputItemFunctionCallOutputOutputUnionParam{OfString: openai.String(result)}}})
		}
	}
	params := api.ResponseNewParams{
		Model:        m.name,
		Instructions: openai.String(request.Instructions),
		Input:        api.ResponseNewParamsInputUnion{OfInputItemList: input},
		Store:        openai.Bool(false), // the host keeps the conversation, so the model service does not store it
		Include:      []api.ResponseIncludable{api.ResponseIncludableReasoningEncryptedContent},
	}
	for _, tool := range request.Tools {
		params.Tools = append(params.Tools, api.ToolUnionParam{OfFunction: &api.FunctionToolParam{
			Name: tool.Name, Description: openai.String(tool.Description), Parameters: tool.Parameters, Strict: openai.Bool(true)}})
	}
	return params
}

func readReply(response api.Response) Reply {
	reply := Reply{Text: response.OutputText(), InputTokens: response.Usage.InputTokens, OutputTokens: response.Usage.OutputTokens}
	for _, item := range response.Output {
		switch item.Type {
		case "function_call":
			call := item.AsFunctionCall()
			reply.Calls = append(reply.Calls, Call{call.CallID, call.Name, call.Arguments})
		case "reasoning":
			if notes := item.AsReasoning(); notes.EncryptedContent != "" {
				reply.reasoning = append(reply.reasoning, reasoning{notes.ID, notes.EncryptedContent})
			}
		}
	}
	return reply
}
