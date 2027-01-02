# Claude skills and a guard hook for GitOps

11 [Claude Code](https://code.claude.com/docs/en/overview) skills for running a Kubernetes cluster from Git, and a hook
that checks each shell command before Claude runs it. They come from a homelab on k3s, ArgoCD, Vault and Gitea.

The idea: Claude investigates, prepares and opens pull requests. A person merges, and approves every live change.

This is a proof of concept from a homelab, shared as is. Read a skill before you use it.

⚠️ **The hook catches mistakes, not intent.** Set up branch protection and a restricted bot account first. They are the real
controls.

## Skills

| Skill | Use it for | Needs |
|---|---|---|
| [gitops-health-triage](.claude/skills/gitops-health-triage/SKILL.md) | "What needs attention?" | ArgoCD, Prometheus |
| [argocd-sync-trap-triage](.claude/skills/argocd-sync-trap-triage/SKILL.md) | "I merged it and nothing changed" | ArgoCD |
| [helm-chart-upgrade](.claude/skills/helm-chart-upgrade/SKILL.md) | Planning a breaking chart upgrade in stages | ArgoCD, Helm |
| [backup-protection-triage](.claude/skills/backup-protection-triage/SKILL.md) | "Is this volume really backed up?" | Velero, optionally CloudNativePG |
| [mcp-connectivity-triage](.claude/skills/mcp-connectivity-triage/SKILL.md) | "The pod is healthy, but the tools fail" | MCP servers in Kubernetes |
| [gitea-ci-diagnosis](.claude/skills/gitea-ci-diagnosis/SKILL.md) | "Why is this pull request red?" | Gitea Actions |
| [internal-image-pin](.claude/skills/internal-image-pin/SKILL.md) | Pinning your own image by digest, and proving it runs | Gitea registry, Trivy |
| [vault-approle-rotation](.claude/skills/vault-approle-rotation/SKILL.md) | Replacing a SecretID, with proof before the old one goes | Vault, External Secrets |
| [bot-token-rotation](.claude/skills/bot-token-rotation/SKILL.md) | Replacing a bot's Gitea token, with the same kind of proof | Gitea on PostgreSQL, Vault |
| [session-handoff](.claude/skills/session-handoff/SKILL.md) | Leaving a resume point for another machine | a Git repo |
| [public-release](.claude/skills/public-release/SKILL.md) | Publishing part of a private repo | Python, Gitleaks |

The tool names in them are those of [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers), a set of read-only
MCP servers. Without them, Claude should report what it could not check. You can also change the names to your own tools.

## Set it up

You need Claude Code, Python 3.9 or later, and a Git host with branch protection.

1. **Protect `main`** on your Git host: no direct pushes, and only you can merge.
2. **Create a bot account** that can push branches and cannot merge. Give it its own SSH key, and a host entry with only that
   key, so that it can never fall back to yours:

   ```
   Host git-bot
     HostName git.example.com
     User git
     IdentityFile ~/.ssh/my-bot
     IdentitiesOnly yes
     IdentityAgent none
   ```

   Then add the remote: `git remote add bot ssh://git@git-bot/my-org/gitops.git`.
3. **Copy `.claude/`** into your GitOps repo. If you already have a `.claude/settings.json`, add the hook and the two
   `ask` rules to it instead of replacing it.
4. **Fill in the hook's settings:** copy `.claude/guard.example.json` to `.claude/guard.json`. Until that is done, the hook
   refuses every push. Commit the file in your own repo, so that worktrees have it too.
5. **Fill in the placeholders.** The skills say `<bot>` or `<git-url>`. Define each one once in your `CLAUDE.md`, starting
   from [the example](examples/CLAUDE.md). You do not have to edit the skills.
6. **Start a new session,** accept the question about trusting the folder, and try `/gitops-health-triage`. Until you trust
   it, Claude Code ignores the list of allowed tools in `settings.json`.

[How the hook decides, and how to test it](.claude/README.md).

## What this does not protect

| Do not assume | Because |
|---|---|
| The hook stops a determined agent | It reads the command's text. A script, `python3 -c`, `make` or a Git alias hides what really runs |
| Every wrapper is known | The hook unwraps a fixed list, such as `timeout`, `env` and `sudo`. After an unknown one it looks only for `kubectl` |
| A prompt is a limit | Claude's shell uses your kubeconfig. If that can delete, so can Claude once a command gets past the checks. Give it a read-only identity |
| The hook sees everything Claude does | It runs for the Bash tool only. MCP tools and file edits do not pass through it, and an edit could change the hook itself |
| `kubectl exec` is checked | It is not judged, because reads need it too. Anything can run inside the pod |
| A force push is refused | Only protected branches are. A force push to a feature branch passes |
| Skills are rules | They are instructions. Only permissions, credentials and branch protection enforce anything |
| Read-only is private | Logs, manifests and alerts go to your model provider |
| A command in a skill fits your cluster | Names, namespaces and versions differ. Read it before you run it, above all in the two rotation skills |

## What has been tested

| Check | Result |
|---|---|
| The hook, this copy | Tests pass offline on Python 3.9 and 3.14, on macOS. In a live Claude Code session it refused a push because `guard.json` was missing (December 2026). The wrapper fixes and the two ask rules came later (January 2027): the fixes are tested offline only, the ask rules not at all in a live session. The identity check has not been run live from this copy |
| The hook, earlier private version | Refused a push in a live Claude Code session (December 2026) |
| The skills, earlier private versions | Written from real work on the author's cluster in late 2026. Which ones were followed from start to finish was not recorded |
| The skills, this copy | Tests check their format, links and placeholders. `gitops-health-triage`, `argocd-sync-trap-triage` and `gitea-ci-diagnosis` were each tried once against the author's cluster (December 2026). The other eight have not been run from this copy |
| SecretID rotation commands | Run against a local Vault 2.1 in dev mode: count, compare, rotate and destroy. The Kubernetes parts were stand-ins |
| Bot token commands | Run with stand-ins for `kubectl`, `vault` and `curl`. Never against a real Gitea from this copy |
| The MCP test call | One real call to a running server, through a port-forward |
| The workflow | [Passed on GitHub](https://github.com/aultt/claude-gitops-skills/actions/runs/53075320640) for the first release, `f79a8f2` (1 January 2027, UTC). It runs the tests and the Gitleaks scan |

## Run the tests

```sh
python3 -m unittest discover -s tests -v
```

They need Git and Python, and no network. The workflow also runs [Gitleaks](https://github.com/gitleaks/gitleaks).

## License

[MIT](LICENSE)
