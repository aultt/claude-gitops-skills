# The guard hook

[`hooks/guard_bash.py`](hooks/guard_bash.py) runs before every Bash command that Claude Code wants to run.
[`settings.json`](settings.json) registers it, and also allows eight read-only MCP tools without a question, as an example.

## What it decides

| Command | Decision |
|---|---|
| `git push` to a protected branch, in any spelling: `main`, `HEAD:main`, `+x:main`, `heads/main`, `--delete main`, or a bare push that would go there | refuse |
| `git push --all`, `--mirror`, or a push of all matching branches | refuse |
| `git push` to any remote except the one in `guard.json`, URLs included | refuse |
| `git push` when `ssh -T` does not greet the bot account (a success counts for 10 minutes) | refuse |
| Any `git push` while `guard.json` is missing or incomplete | refuse |
| `security` commands that print secrets from the macOS Keychain | refuse |
| `kubectl`, `helm`, `vault` and `argocd` commands that change something | ask |
| `git push <remote> $BRANCH`, when that could turn out to be a protected branch (`feature/$x` passes) | ask |
| A command it cannot parse that looks like a push or a live change, or a crash of the hook | ask |
| Everything else | no opinion: Claude Code's normal permissions apply |

It reads a command the way the shell does: chained commands, `cd`, `git -C`, a `git switch` earlier in the same command, `if`
and `{`, wrappers such as `timeout`, `sudo` and `xargs`, `$(...)`, `bash -c`, `eval`, comments and redirections. Text in a
heredoc counts only when a shell runs it, so a commit message that mentions a push is fine.

**It cannot see** what a variable holds (it asks), what a script or another program runs (`python3 -c`, `make`), text piped
into a shell (`echo … | bash`), or a Git alias. It does not judge `kubectl exec` or a force push to a feature branch.

## Settings

Copy [`guard.example.json`](guard.example.json) to `guard.json`:

| Setting | Meaning |
|---|---|
| `remote` | the only Git remote that Claude may push to |
| `protected_branches` | the branches that nobody pushes to |
| `ssh_host` | the bot's SSH host, such as `git@git-bot` |
| `ssh_greeting` | part of what `ssh -T <ssh_host>` prints for the bot, such as `Hi there, my-bot!` (Gitea) or `Hi my-bot!` (GitHub) |
| `check_identity` | optional. `false` turns the SSH check off, for example if the bot pushes over HTTPS. Then nothing notices a push with your own account |

Why check the identity? A push with your own key also succeeds, so a successful push proves nothing about who pushed.

## Try it

This feeds the hook a command as text. Nothing runs:

```sh
echo '{"tool_name":"Bash","tool_input":{"command":"kubectl delete pod x"}}' | python3 .claude/hooks/guard_bash.py
```

It prints a decision of `ask`. For a read such as `kubectl get pods` it prints nothing. Start a new session after you add
the hook, and check it there too.
