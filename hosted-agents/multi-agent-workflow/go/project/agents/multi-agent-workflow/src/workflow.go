package main

import (
	"context"
	"errors"
	"strings"

	"agent/foundryhost"
)

// Both agents get the same rules and facts, so the reviewer can check the draft and refuse on its own.
const (
	drafterRole = "\nYour role\n- You write the draft answer to the user's message. A reviewer checks it next.\n"
	reviewRole  = "\nYour role\n- You check the draft above against the approved facts and the rules, and correct it. Reply with the final " +
		"answer to the user only. Do not mention the draft or the review.\n"
)

// build: drafter -> reviewer. The caller sees only the reviewer's text. To add a step, add an agent and pass it what came before.
func build(newAgent foundryhost.NewAgent) foundryhost.Handler {
	drafter := newAgent("drafter", instructions+drafterRole)
	reviewer := newAgent("reviewer", instructions+reviewRole)
	return func(ctx context.Context, turn foundryhost.Turn, say func(string)) (*foundryhost.Pause, error) {
		draft, err := drafter.Run(ctx, turn.Messages(), func(string) {}) // the caller never sees the draft
		if err != nil {
			return nil, err
		}
		if strings.TrimSpace(draft) == "" {
			return nil, errors.New("the drafter wrote nothing")
		}
		// The draft is a message from someone else, so the reviewer does not take it for its own words.
		_, err = reviewer.Run(ctx, append(turn.Messages(), foundryhost.Message{Role: "user", Text: draft}), say)
		return nil, err
	}
}
