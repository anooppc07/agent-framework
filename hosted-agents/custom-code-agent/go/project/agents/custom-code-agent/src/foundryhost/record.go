package foundryhost

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"slices"

	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/propagation"
	"go.opentelemetry.io/otel/trace"
)

const (
	recordName    = "agent.run"
	recordTracer  = "agent.records" // each span of this tracer is also sent as a custom event
	recordVersion = "1"             // raise it when you add, rename or remove a field
	mostToolCalls = 50              // listed by name in one record; tool_call_count has the real number
)

var traceContext propagation.TraceContext

// ForwardTrace sends the run's trace ID with a request, so that the call can be joined to the run.
func ForwardTrace(ctx context.Context, header http.Header) {
	traceContext.Inject(ctx, propagation.HeaderCarrier(header))
}

// TraceID is the trace of the current request.
func TraceID(ctx context.Context) string { return trace.SpanContextFromContext(ctx).TraceID().String() }

type runIDKey struct{}

type runIDs struct{ run, conversation string }

// withRunIDs names the request that the runs in ctx belong to.
func withRunIDs(ctx context.Context, run, conversation string) context.Context {
	return context.WithValue(ctx, runIDKey{}, runIDs{run, conversation})
}

type toolCall struct {
	Name    string `json:"name"`
	Outcome string `json:"outcome"`
}

// run collects one record: which agent version ran, which tools it chose, and how it ended. Never what was said.
type run struct {
	ids                       runIDs
	step                      string
	instructions              string // a fingerprint, not the text
	tools                     []toolCall
	inputTokens, outputTokens int64
	record, span              trace.Span // span is the same run in OpenTelemetry's names for AI agents
}

// startRun records the run of an agent and traces its steps. The traces hold no message or tool text.
func (a *Agent) startRun(ctx context.Context) (context.Context, *run) {
	sum := sha256.Sum256([]byte(a.instructions))
	r := &run{step: a.name, instructions: hex.EncodeToString(sum[:])[:12]}
	r.ids, _ = ctx.Value(runIDKey{}).(runIDs)
	ctx, r.record = otel.Tracer(recordTracer).Start(ctx, recordName)
	ctx, r.span = startStep(ctx, trace.SpanKindInternal, "invoke_agent", a.name, attribute.String("gen_ai.agent.name", a.name))
	return ctx, r
}

func (r *run) finish(ctx context.Context, err error) {
	r.span.SetAttributes(usage(r.inputTokens, r.outputTokens)...)
	endStep(r.span, err)
	r.end(ctx, r.record, outcomeOf(err), err)
}

// ask is one call to the model.
func (r *run) ask(ctx context.Context, model Model, request Request, say func(string)) (Reply, error) {
	name := os.Getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME")
	ctx, span := startStep(ctx, trace.SpanKindClient, "chat", name, attribute.String("gen_ai.request.model", name))
	err := errors.New("panicked")
	defer func() { endStep(span, err) }()
	reply, err := model.Ask(ctx, request, say)
	r.inputTokens, r.outputTokens = r.inputTokens+reply.InputTokens, r.outputTokens+reply.OutputTokens
	span.SetAttributes(usage(reply.InputTokens, reply.OutputTokens)...)
	return reply, err
}

// call is one tool call.
func (r *run) call(ctx context.Context, tools []Tool, call Call) string {
	name := call.Name
	if !slices.ContainsFunc(tools, func(t Tool) bool { return t.Name == name }) {
		name = "unknown" // the model made the name up, so it can hold anything
	}
	ctx, span := startStep(ctx, trace.SpanKindInternal, "execute_tool", name,
		attribute.String("gen_ai.tool.name", name), attribute.String("gen_ai.tool.call.id", call.ID), attribute.String("gen_ai.tool.type", "function"))
	result, err := runTool(ctx, tools, call)
	endStep(span, err)
	outcome := "ok"
	if err != nil {
		outcome = "error"
	}
	r.tools = append(r.tools, toolCall{name, outcome})
	return result
}

// startStep and endStep trace one step, with OpenTelemetry's names for AI agents.
func startStep(ctx context.Context, kind trace.SpanKind, operation, target string, fields ...attribute.KeyValue) (context.Context, trace.Span) {
	fields = append(fields, attribute.String("gen_ai.operation.name", operation), attribute.String("gen_ai.provider.name", "microsoft.foundry"))
	return otel.Tracer("agent").Start(ctx, operation+" "+target, trace.WithSpanKind(kind), trace.WithAttributes(fields...))
}

func endStep(span trace.Span, err error) {
	if err != nil {
		span.SetAttributes(attribute.String("error.type", errorType(err)))
		span.SetStatus(codes.Error, "")
	}
	span.End()
}

func usage(input, output int64) []attribute.KeyValue {
	return []attribute.KeyValue{attribute.Int64("gen_ai.usage.input_tokens", input), attribute.Int64("gen_ai.usage.output_tokens", output)}
}

// errorType is the type only: an error's text can hold data.
func errorType(err error) string {
	if err == nil {
		return ""
	}
	return fmt.Sprintf("%T", err)
}

func outcomeOf(err error) string {
	if err != nil {
		return "failed"
	}
	return "completed"
}

// recordRefused records a request that never reached the model.
func recordRefused(ctx context.Context) {
	refused := &run{}
	refused.ids, _ = ctx.Value(runIDKey{}).(runIDs)
	ctx, span := otel.Tracer(recordTracer).Start(ctx, recordName)
	refused.end(ctx, span, "refused", nil)
}

// RecordEvent sends a custom event of your own, such as a person's decision, with the IDs of the run. Never put text from a user in it.
func RecordEvent(ctx context.Context, name string, fields ...attribute.KeyValue) {
	ids, _ := ctx.Value(runIDKey{}).(runIDs)
	_, span := otel.Tracer(recordTracer).Start(ctx, name)
	span.SetAttributes(fields...)
	span.SetAttributes(
		attribute.String("schema_version", recordVersion),
		attribute.String("run_id", ids.run),
		attribute.String("conversation_id", ids.conversation),
		attribute.String("trace_id", span.SpanContext().TraceID().String()),
	)
	span.End()
}

// end writes the record as the attributes of the run's span. The exporter also sends them as the custom event agent.run.
func (r *run) end(ctx context.Context, span trace.Span, outcome string, err error) {
	listed, _ := json.Marshal(append([]toolCall{}, r.tools[:min(len(r.tools), mostToolCalls)]...))
	if err != nil {
		span.SetStatus(codes.Error, "")
	}
	span.SetAttributes(
		attribute.String("schema_version", recordVersion),
		attribute.String("run_id", r.ids.run),
		attribute.String("conversation_id", r.ids.conversation),
		attribute.String("trace_id", span.SpanContext().TraceID().String()),
		attribute.String("step", r.step),
		attribute.String("instructions_version", r.instructions),
		attribute.String("model", os.Getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME")),
		attribute.String("outcome", outcome),
		attribute.String("error_type", errorType(err)),
		attribute.String("tool_calls", string(listed)),
		attribute.Int("tool_call_count", len(r.tools)),
		attribute.Int64("input_tokens", r.inputTokens),
		attribute.Int64("output_tokens", r.outputTokens),
	)
	span.End()
	slog.InfoContext(ctx, "agent run", "run_id", r.ids.run, "outcome", outcome, "trace_id", span.SpanContext().TraceID().String())
}
