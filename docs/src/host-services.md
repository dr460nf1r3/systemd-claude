# Services on the host

A machine cannot reach services on the host. To use one of them, for example a database, a development server or an MCP server, forward its port with `ports`.

## Forwarding a port

Add the port to the [configuration](./configuration.md) of the machine:

```toml
ports = [5432]
```

For a machine that the NixOS module declares, set the option instead:

```nix
{
  programs.systemd-claude.machines.claude.ports = [ 5432 ];
}
```

When you create a machine with `systemd-claude create`, add `--port 5432`.

After a restart of the machine, `127.0.0.1:5432` in the machine leads to `127.0.0.1:5432` on the host. The port number is the same on both sides, and only TCP is supported. The service has to listen on `127.0.0.1` or on all addresses of the host. If it only listens on another address, such as the one of the local network, it cannot be forwarded.

The network filter does not apply to forwarded ports, so no entry in `allow_networks` is needed.

> [!WARNING]
> Every program in the machine can use a forwarded service. Many services trust all connections from `127.0.0.1` and do not ask for a password. Claude Code then has full access to their data.

## Limiting a port

`port_rules` limits a port to certain HTTP requests. A rule consists of the port, a method and a path:

```toml
ports = [8080]
port_rules = ["8080 GET /docs/*", "8080 GET /health"]
```

All other requests to this port are refused. `*` as the method stands for all methods. In a path, `*` matches any characters, including `/`. Query strings are not checked. A port without a rule is not filtered.

An MCP server receives all calls on the same path. To limit it to some of its tools, add their names to the rule for `POST`:

```toml
ports = [8080]
port_rules = [
  "8080 GET /mcp",
  "8080 DELETE /mcp",
  "8080 POST /mcp search read_*",
]
```

Claude Code still sees the other tools in the list, but calls to them fail. MCP resources and prompts are refused as well.

- Only HTTP without TLS is supported. WebSockets and requests without a `Content-Length` are refused.
- Refused requests are in the journal of `systemd-claude-<name>-port-<port>.service` on the host.

## MCP servers

An MCP server that uses HTTP can run on the host and be used from the machine. Forward its port, then register it in the machine:

```console
$ systemd-claude shell claude claude mcp add --scope user \
  --transport http <server> http://127.0.0.1:<port>/mcp
```

where the first `claude` is the name of the machine, `<server>` is a name of your choice and `<port>` is the forwarded port. The path `/mcp` is common, but depends on the server. Run the command in one of the shares.

To register the server on its own in a new machine, use the [setup script](./configuration.md#packages-and-setup-script):

```toml
ports = [8080]
setup = """
claude mcp remove --scope user example || true
claude mcp add --scope user --transport http example http://127.0.0.1:8080/mcp
"""
```

`claude mcp add` fails if the server is already registered. The first line removes it, so that the script also works when it runs again.

An MCP server that Claude Code starts as a program (_stdio_) runs in the machine and has to be installed there. It only needs a port if it connects to a service on the host.

## Example: ai-memory

[ai-memory](https://github.com/akitaonrails/ai-memory) is a long-term memory for coding agents. If its server runs on the host, sessions on the host and in the machine share the same memory. It listens on port 49374 by default:

```toml
ports = [49374]
setup = """
claude mcp remove --scope user ai-memory || true
claude mcp add --scope user --transport http ai-memory http://127.0.0.1:49374/mcp
"""
```

This provides the tools of ai-memory. To record sessions as well, Claude Code needs the hooks of ai-memory, and these start the `ai-memory` program in the machine. There are two ways to add them:

- Install ai-memory in the machine and run `ai-memory install-hooks --agent claude-code` there. This prints the hooks. Add `--apply` to write them to the settings of Claude Code.
- If ai-memory is installed on the host as a plugin in `~/.claude/skills/`, add `skills` to [`claude_config`](./configuration.md#skills-and-instructions-from-the-host). The plugin contains the hooks and the MCP server, so the setup script is not needed. The programs that it starts have to exist in the machine at the same path. With Home Manager, this is the case on Garuda Linux machines, because they see the `/nix/store/` of the host.

> [!NOTE]
> The machine can read and change the whole memory, including the pages of projects that are not shared with it.

To let the machine search and read the memory, but not change it, [limit the port](#limiting-a-port):

```toml
port_rules = [
  "49374 GET /mcp",
  "49374 DELETE /mcp",
  "49374 POST /mcp memory_query memory_read_page memory_recent",
]
```

This also stops the hooks from recording sessions, because they use other paths.

## Troubleshooting

To test a port, connect to it from the machine:

```console
$ systemd-claude shell claude curl --verbose http://127.0.0.1:8080/
```

- If the connection is refused, the port is not forwarded. Check `ports` and restart the machine.
- If the connection is reset or closed without an answer, the service does not run on the host or does not listen on `127.0.0.1`. `ss --listening --tcp --numeric` on the host lists the addresses.
- If another program in the machine already uses the port, the forwarding cannot start. `systemctl status systemd-claude-port-<port>.socket` in the machine shows the error.

The journal of the host has the messages of `systemd-claude-<name>-port-<port>.service`.
