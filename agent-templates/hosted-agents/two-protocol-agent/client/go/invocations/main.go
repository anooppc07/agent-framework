// Send a one-shot job to the agent with the Invocations protocol, through the AI gateway.
//
//	go run ./invocations "What are the support hours?"
//	go run ./invocations -stream "What are the support hours?"
//
// Nothing is remembered between calls. For a conversation use the program one folder up. Settings come from environment variables (see
// README.md). Sign in with `az login` first. The token is requested for the gateway's agent app and is never printed or stored.
package main

import (
	"bufio"
	"bytes"
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/Azure/azure-sdk-for-go/sdk/azcore"
	"github.com/Azure/azure-sdk-for-go/sdk/azcore/policy"
	"github.com/Azure/azure-sdk-for-go/sdk/azidentity"
)

func invoke(ctx context.Context, credential azcore.TokenCredential, text string, stream bool, screen io.Writer) error {
	gateway, project, appID := os.Getenv("GATEWAY_URL"), os.Getenv("PROJECT"), os.Getenv("AGENTS_APP_ID")
	if gateway == "" || project == "" || appID == "" {
		return errors.New("set GATEWAY_URL, PROJECT and AGENTS_APP_ID (see README.md)")
	}
	token, err := credential.GetToken(ctx, policy.TokenRequestOptions{Scopes: []string{appID + "/.default"}})
	if err != nil {
		return fmt.Errorf("no token for the gateway's agent app: %w", err)
	}
	body, err := json.Marshal(map[string]any{"input": text, "stream": stream})
	if err != nil {
		return err
	}
	address := fmt.Sprintf("%s/ai/%s/%s/endpoint/protocols/invocations?api-version=v1", strings.TrimRight(gateway, "/"), project,
		cmp.Or(os.Getenv("AGENT_NAME"), "two-protocol-agent"))
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, address, bytes.NewReader(body))
	if err != nil {
		return err
	}
	request.Header.Set("Authorization", "Bearer "+token.Token)
	request.Header.Set("Content-Type", "application/json")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		return err
	}
	defer func() { _ = response.Body.Close() }()
	if response.StatusCode != http.StatusOK {
		detail, _ := io.ReadAll(io.LimitReader(response.Body, 500))
		return fmt.Errorf("the gateway answered HTTP %d (x-correlation-id: %s): %s", response.StatusCode,
			cmp.Or(response.Header.Get("x-correlation-id"), "-"), detail)
	}
	if !stream {
		var reply struct {
			Output string `json:"output"`
		}
		if err := json.NewDecoder(response.Body).Decode(&reply); err != nil {
			return err
		}
		_, err := fmt.Fprintln(screen, reply.Output)
		return err
	}
	lines := bufio.NewScanner(response.Body)
	for lines.Scan() {
		data, ok := strings.CutPrefix(lines.Text(), "data: ")
		if !ok {
			continue
		}
		var event struct{ Type, Text, Message string }
		if err := json.Unmarshal([]byte(data), &event); err != nil {
			return err
		}
		switch event.Type {
		case "delta":
			_, _ = fmt.Fprint(screen, event.Text)
		case "error":
			return fmt.Errorf("the agent failed: %s", event.Message)
		}
	}
	_, _ = fmt.Fprintln(screen)
	return lines.Err()
}

func run() error {
	stream := flag.Bool("stream", false, "print the answer as it arrives")
	flag.Parse()
	if flag.NArg() != 1 {
		return errors.New(`usage: go run ./invocations [-stream] "your text"`)
	}
	credential, err := azidentity.NewDefaultAzureCredential(nil)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 180*time.Second)
	defer cancel()
	return invoke(ctx, credential, flag.Arg(0), *stream, os.Stdout)
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
