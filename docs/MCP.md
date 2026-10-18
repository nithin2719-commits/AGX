# Outside tools (MCP)

MCP, the Model Context Protocol, is the common way tools are offered to AI
assistants. An MCP server is a small program that lists tools (search GitHub,
query a database, read Notion, drive Figma, draw diagrams …) and runs them when
asked. Connect one and AGX's assistant can use its tools in `agx` and in the web
app.

```bash
agx mcp add drawio npx -y @drawio/mcp        # connect a server: a name and the command that starts it
agx mcp                                      # what is connected, and each server's tools
agx mcp remove drawio
```

The same inside agx: `/mcp`, `/mcp add …`. After that, just ask:

```
› Find draw.io shapes for "database" and name the first three.
 ? Let the drawio server run search_shapes?   y yes  n no  a always
   ⎿  used drawio's search_shapes · 484 characters
 ● 1. 0 to 1 …
```

## The config

Servers live in `~/.agx/mcp.json` (mode 600, since `env` may hold keys), in the
shape Claude Desktop and other apps use, so you can paste a block from their
docs:

```json
{
  "mcpServers": {
    "github": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "…"}
    },
    "notes": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "~/Notes"],
      "trust": true
    }
  }
}
```

`"disabled": true` keeps a server in the file without starting it. `cwd` sets
the folder it starts in (your home by default). `AGX_MCP_CONFIG` points at a
different file.

## You stay in charge

A server's tools can do anything that program can, so **the assistant asks
before every call**: in `agx` with the arguments it will send (**a** allows that
tool for the rest of the chat), in the web app as a Yes / Always / No card, and
on your phone when the session is on [remote control](REMOTE.md). Two kinds of
calls are not asked about:

- tools the server itself marks read-only (`readOnlyHint`), and
- every tool of a server you mark `"trust": true`.

Plan mode (<kbd>Shift</kbd>+<kbd>Tab</kbd>) only offers read-only tools.
`agx exec --yes` allows them all. Routines, watchers, helper agents, the phone
assistant and the `/v1` API do not get MCP tools.

What a tool returns goes to the model like a web page does, so treat servers
the way you treat any program you install: only connect ones you trust.

## How it works

`mcpclient.py` starts each server on first use as a child of the AGX process
(stdio, JSON-RPC 2.0, one message per line), asks for its tools (all pages of
them) and keeps it running for the rest of the session; the list is refreshed
every ten minutes. Each tool is offered to the model as
`mcp__<server>__<tool>` with the server's own description and input schema.
A server that fails to start is left out and named by `agx mcp`. Text, embedded
resources and structured results come back to the model (up to 30,000
characters); pictures and audio are noted but not passed on.
