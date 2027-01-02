// Package fakemodel is a hand-written stand-in for the model, for tests: no Azure, no cost. It is not part of the agent.
package fakemodel

import (
	"context"
	"sync"

	"agent/foundryhost"
)

// Call is one call that a fake model received.
type Call struct {
	Agent string
	Texts []string // the text of each message, oldest first
}

// Models answers with Reply and records every call.
type Models struct {
	Reply func(call Call) (string, error)

	mutex sync.Mutex
	calls []Call
}

// Calls returns what was recorded.
func (m *Models) Calls() []Call {
	m.mutex.Lock()
	defer m.mutex.Unlock()
	return append([]Call(nil), m.calls...)
}

// NewAgent has the type foundryhost.NewAgent.
func (m *Models) NewAgent(name, instructions string, tools ...foundryhost.Tool) *foundryhost.Agent {
	return foundryhost.AgentsOn(m)(name, instructions, tools...)
}

// Ask implements foundryhost.Model.
func (m *Models) Ask(_ context.Context, request foundryhost.Request, say func(string)) (foundryhost.Reply, error) {
	call := Call{Agent: request.Agent}
	for _, message := range request.Messages {
		call.Texts = append(call.Texts, message.Text)
	}
	m.mutex.Lock()
	m.calls = append(m.calls, call)
	m.mutex.Unlock()
	text, err := m.Reply(call)
	if err != nil {
		return foundryhost.Reply{}, err
	}
	say(text)
	return foundryhost.Reply{Text: text}, nil
}
