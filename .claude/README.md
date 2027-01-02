# The guard hook

[`hooks/guard_bash.py`](hooks/guard_bash.py) runs before every Bash command that Claude Code wants to run.
[`settings.json`](settings.json) registers it, and also allows eight read-only MCP tools without a question, as an example.
It also holds two [ask rules](#ask-rules-behind-the-hook) for `kubectl delete`.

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

Wrappers come from a list, `WRAPPERS` in the script. After a command that is not on it, such as `parallel`, `strace` or `k3s`,
the hook still asks when a `kubectl` command that changes something follows as separate words. `git push`, `helm`, `vault` and
`argocd` get no such fallback: add your own wrappers to the list.

**It cannot see** what a variable holds (for the branch of a push, it asks), what a script or another program runs (`python3 -c`, `make`), text piped
into a shell (`echo … | bash`), a quoted remote command (`ssh host 'kubectl delete …'`), a program name in a variable
(`$K delete`), or a Git alias. It does not judge `kubectl exec` or a force push to a feature branch.

## Ask rules behind the hook

`settings.json` has two permission rules, `Bash(kubectl delete *)` and `Bash(kubectl * delete *)`. The second is for options
before the verb, as in `kubectl -n prod delete`. Claude Code checks them itself, so they should still prompt if the hook does
not run. They come from the [Claude Code documentation](https://code.claude.com/docs/en/permissions) and have not been tried
on their own in a live session.

- They see through `timeout`, `time`, `nice`, `nohup` and `stdbuf`, but not `sh -c '…'`, which the hook does read.
- `*` matches any text, so a harmless command with the separate word `delete` can prompt too.
- They cover `kubectl delete` only. Add rules for other commands you care about, such as `kubectl drain` or `helm uninstall`.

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
