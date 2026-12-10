# MCP (Model Context Protocol)

Ocean Code is both an MCP **client** and an MCP **server** — it can call other
tools' MCP servers, and other tools can call it.

## As a client: `/mcp`

Reads `~/.claude.json` (`mcpServers`, same config Claude Code uses) and
`~/.ocean/mcp.json` (same shape). Both real transports are supported:

```json
{
  "mcpServers": {
    "agentproof": {"type": "http", "url": "https://agentproofchain.com/mcp"},
    "github": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"]}
  }
}
```

- **HTTP / streamable-http**: needs a `url` (and optionally `headers`, e.g. a
  bearer token)
- **stdio**: needs a `command` (+ `args`, `env`) — this is how the official
  Anthropic servers (GitHub, Postgres, filesystem, ...) actually ship

```
/mcp                              list configured servers
/mcp agentproof                   list that server's tools
/mcp agentproof notary_open_log {"name": "my-agent"}
```

Verified live against the real `agentproofchain.com/mcp` production server
(10 tools: notary logging, `verify_log`, `lanturn_live`, the AgentProof
Network directory) and against a real stdio server already sitting in
`~/.claude.json` — both work through the same `/mcp` command.

## As a server: `ocean mcp-server`

The other direction — point any MCP client at Ocean Code itself:

```json
{
  "mcpServers": {
    "ocean-code": {"command": "ocean", "args": ["mcp-server"]}
  }
}
```

One tool, `ocean_task(prompt, cwd?)` — runs a real task through Ocean Code's
own agent loop (plan → act → verify → self-critique → fix) and returns the
result.

!!! warning "Same trust level as `ocean -p PROMPT --yes`"
    Once a client is configured to use this server, it can write files and
    run commands in the given directory without a per-action confirmation —
    there's no terminal to ask at, the same way any other file/bash-capable
    MCP server works. Trust is established once, when you add it to a
    client's config, not per call.
