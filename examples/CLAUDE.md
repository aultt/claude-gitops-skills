# CLAUDE.md (example)

Copy this into the `CLAUDE.md` of your own GitOps repo and fill in the values. The skills use these placeholders, and
Claude takes the values from here.

## Values

| Placeholder | Value |
|---|---|
| `<git-url>` | `https://git.example.com` |
| `<owner>/<repo>` | `my-org/gitops` |
| `<bot>` | `my-bot`, commits as `my-bot@example.com` |
| `<bot-remote>` | `bot` (`ssh://git@git-bot/my-org/gitops.git`) |
| `<bot-ssh-host>` | `git@git-bot`, a host in `~/.ssh/config` with only the bot's key |
| `<operator>` | the person who merges and runs live changes |
| `<handoff-dir>` | `docs/handoffs` |

MCP servers: `mcp-k8s`, `mcp-argocd`, `mcp-prometheus`, `mcp-vault`, `mcp-gitea`. All are read-only.

## Rules

- ArgoCD syncs `main` to the cluster. Every change is a pull request that the operator merges. Claude never merges and never
  pushes to `main`.
- Push feature branches to `<bot-remote>`. Before the first push, `ssh -T <bot-ssh-host>` must greet `<bot>`.
- Claude prepares live changes (`kubectl`, `helm`, `vault`, `argocd`). The operator approves each one.
- Never read or print Secret values, tokens or keys.
- A merged pull request or a `Synced` app does not prove that something works. Check the effect.

## Current freezes

Things that must not be touched now, with the reason and who can lift it. Skills read this list first.

- None.
