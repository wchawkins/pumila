# Security policy

pumila runs a language model that can edit files and run commands on your machine, serves a local web UI, and talks to editors over stdio. We take reports seriously.

## Reporting a problem

**Please don't open a public issue.** Report it privately through GitHub: on this repository's **Security** tab, choose **Report a vulnerability**. Include:
- what an attacker can do, and under what conditions;
- the steps to reproduce, and the version or commit;
- your OS, Ollama version and model, if they matter.

We'll acknowledge the report, keep you updated while we investigate, and credit you in the fix unless you'd rather not be named.

## Supported versions

pumila is pre-alpha. Security fixes go into the next release; only the latest release (and `main`) is supported.

## What's in scope

These are the protections pumila promises. A way around any of them is a vulnerability:

- **Workspace sandbox.**
  - Model-supplied paths can't reach outside the workspace, including through `..`, absolute paths or symlinks.
  - Secrets (`.env`, private keys) are refused unless explicitly allowed.
  - `.git/` is read-only to the agent.
- **Approvals.**
  - In `ask` mode, writes and commands don't run without the user's approval; in `auto-edit`, commands don't.
  - In `read-only` mode, they're impossible.
  - A project's `.pumila/config.toml` (or `.smolcoder/config.toml`, its name before 0.4.0) can't loosen the mode, allow secrets or change the router.
- **Command environment.** Variables that look like credentials are removed before agent commands run. Stopping a run kills the command's whole process group.
- **Editor adapter (`pumila acp`).** Nothing a tool runs can read the editor's messages or write into the protocol stream.
- **Web UI.**
  - It binds only to localhost.
  - Every request needs the server token.
  - Non-loopback `Host` headers are refused (DNS rebinding).
  - Writes from a foreign `Origin` are refused (CSRF).
  - The token file is readable only by its owner.

## What's out of scope

- **`full-auto` mode.** Nothing asks before acting, so it's meant for throwaway checkouts or containers. Commands run as your user. The sandbox restricts the agent's file tools, not what an approved shell command can do.
- **Model output.** Bad or insecure code the model writes, that a user then approves.
- **Machine access.** Attacks that already require control of your user account, or of the Ollama server.
