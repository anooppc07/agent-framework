package foundryhost

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"runtime/debug"
	"slices"
	"strings"
)

// mostModelCalls ends a run whose model keeps calling tools, so that one question cannot cost without limit.
const mostModelCalls = 20

// Agent is a model with its instructions and its tools. It keeps nothing between runs, so one Agent can serve requests at the same time.
type Agent struct {
	name, instructions string
	tools              []Tool
	model              Model
}

// NewAgent builds an agent on a model. The real one comes from Models; tests pass a fake.
type NewAgent func(name, instructions string, tools ...Tool) *Agent

// AgentsOn returns a NewAgent for a model.
func AgentsOn(model Model) NewAgent {
	return func(name, instructions string, tools ...Tool) *Agent { return &Agent{name, instructions, tools, model} }
}

// Model answers one request. It calls say for each piece of the text.
type Model interface {
	Ask(ctx context.Context, request Request, say func(text string)) (Reply, error)
}

// Request is everything the model sees.
type Request struct {
	Agent        string // the agent's name, for the traces and for tests
	Instructions string
	Messages     []Message // oldest first
	Steps        []Step    // what the model already did in this run
	Tools        []Tool
}

// Step is one reply of the model in which it called tools, with what they returned.
type Step struct {
	Reply   Reply
	Results []string // one for each of Reply.Calls
}

// Reply is what the model answered: text, or tool calls, or both.
type Reply struct {
	Text                      string
	Calls                     []Call
	InputTokens, OutputTokens int64

	reasoning []reasoning // returned to the model with the next request
}

// Call is one tool call. The model wrote the arguments, so they are untrusted.
type Call struct{ ID, Name, Arguments string }

// Tool is your own code that the model may call.
type Tool struct {
	Name, Description string
	Parameters        map[string]any // JSON Schema
	Run               func(ctx context.Context, arguments string) (string, error)
}

// Parameter is one input of a tool. The model reads the description.
type Parameter struct{ Name, Description string }

// NewTool makes a tool from a function. In is a struct with one string field and JSON name for each parameter; all are required. An
// argument that is missing, unknown or of another type never reaches the function.
func NewTool[In any](name, description string, parameters []Parameter, function func(context.Context, In) (string, error)) Tool {
	properties, required := map[string]any{}, []string{}
	for _, p := range parameters {
		properties[p.Name] = map[string]any{"type": "string", "description": p.Description}
		required = append(required, p.Name)
	}
	return Tool{name, description,
		map[string]any{"type": "object", "properties": properties, "required": required, "additionalProperties": false},
		func(ctx context.Context, arguments string) (string, error) {
			var given map[string]*string
			if json.Unmarshal([]byte(arguments), &given) != nil {
				return "", ArgumentsError("The arguments must be a JSON object of strings.")
			}
			for _, name := range required {
				if given[name] == nil {
					return "", ArgumentsError("The argument " + name + " is missing.")
				}
			}
			var in In
			decoder := json.NewDecoder(strings.NewReader(arguments))
			decoder.DisallowUnknownFields()
			if decoder.Decode(&in) != nil {
				return "", ArgumentsError("Only these arguments are allowed: " + strings.Join(required, ", ") + ".")
			}
			return function(ctx, in)
		}}
}

// ArgumentsError says what is wrong with the arguments. The model reads it and can try again.
type ArgumentsError string

func (e ArgumentsError) Error() string { return string(e) }

// RunError says why a run ended without an answer.
type RunError string

func (e RunError) Error() string { return string(e) }

// Run asks the model, runs the tools it calls, and repeats that until it answers without a tool call. It returns the whole text, and
// calls say for each piece as it arrives.
func (a *Agent) Run(ctx context.Context, messages []Message, say func(text string)) (text string, err error) {
	ctx, current := a.startRun(ctx)
	finished := false
	defer func() {
		if !finished && err == nil {
			err = errors.New("panicked") // recorded as failed; the panic goes on
		}
		current.finish(ctx, err)
	}()
	var all strings.Builder
	request := Request{a.name, a.instructions, messages, nil, a.tools}
	for range mostModelCalls {
		reply, err := current.ask(ctx, a.model, request, func(piece string) {
			all.WriteString(piece)
			say(piece)
		})
		if err != nil {
			return "", err
		}
		if len(reply.Calls) == 0 {
			finished = true
			return all.String(), nil
		}
		step := Step{Reply: reply}
		for _, call := range reply.Calls { // one after the other: two calls may change the same thing
			step.Results = append(step.Results, current.call(ctx, a.tools, call))
		}
		request.Steps = append(request.Steps, step)
	}
	return "", RunError(fmt.Sprintf("the model called tools %d times without an answer", mostModelCalls))
}

// runTool always returns something that the model can read. It never sees the text of an error, because that can hold data; the log does.
func runTool(ctx context.Context, tools []Tool, call Call) (result string, err error) {
	at := slices.IndexFunc(tools, func(t Tool) bool { return t.Name == call.Name })
	if at < 0 {
		return "Error: there is no such tool.", RunError("unknown tool")
	}
	defer func() {
		if p := recover(); p != nil {
			err = fmt.Errorf("panic: %v", p)
			slog.ErrorContext(ctx, "tool panicked", "tool", call.Name, "panic", p, "stack", string(debug.Stack()))
			result = "Error: the tool failed."
		}
	}()
	result, err = tools[at].Run(ctx, call.Arguments)
	var wrong ArgumentsError
	if errors.As(err, &wrong) {
		return "Error: " + string(wrong), err
	}
	if err != nil {
		slog.ErrorContext(ctx, "tool failed", "tool", call.Name, "error", err)
		return "Error: the tool failed.", err
	}
	return result, nil
}

// Messages is the conversation, with the new message last.
func (t Turn) Messages() []Message {
	return append(slices.Clone(t.History), Message{"user", t.Text})
}

// Converse is the plain Handler: the agent answers the conversation.
func Converse(a *Agent) Handler {
	return func(ctx context.Context, turn Turn, say func(string)) (*Pause, error) {
		_, err := a.Run(ctx, turn.Messages(), say)
		return nil, err
	}
}
