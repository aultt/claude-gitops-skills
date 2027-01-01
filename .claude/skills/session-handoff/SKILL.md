---
name: session-handoff
description: "Use when asked to Prepare a handoff, switch machines, write a sign-off, overnight or end-of-day handoff, or leave a resume point for another machine or session: gathers fresh, timestamped state, waits for in-flight checks instead of guessing their outcome, and delivers the handoff as a pull request, never only as a chat message or a local file."
---

# Session handoff

## When to use

- "Prepare a handoff", "write the overnight handoff", "leave a resume point", "I'm switching machines".
- For one issue or for the whole session. The procedure is the same.
- Not for "where are we on X?": answer that in chat.

**The result is a pull request.** The handoff is a file, `<handoff-dir>/<YYYY-MM-DD>-<topic>-handoff.md`, that the operator
merges. The next machine starts from `git pull`, so a chat answer, a scratch file or a comment does not reach it.

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers); find them with
your client's tool search. Report a missing tool as UNKNOWN.

- `mcp-gitea`: `list_prs`, `get_pr`, `get_issue`, `get_issue_comments`, `list_branches`.
- `mcp-k8s`: `list_nodes`, `list_pods`; `mcp-prometheus`: `list_alerts`; `mcp-argocd`: `list_apps`.
- Local: `git fetch`, `git log`, `git worktree list`, `ssh -T <bot-ssh-host>`.
- A tool of your own that opens a pull request as `<bot>`, or give the operator the link to open it.

## Procedure

1. **Scope.** Note the topic, the machine it moves to, and the newest existing handoff. Say whether this one **replaces** it
   or covers one topic, so that everything else still resumes from the old one.
2. **Finish what is running, or freeze it.** Wait for background commands, rollouts and checks. If something cannot finish,
   record it as *not finished*, with the exact command to run again.
   ⚠️ **Never write "passed", "green" or "verified" for a result you have not seen.** If a check fails while you write, the
   handoff starts with that failure.
3. **Read the state fresh,** with a time (UTC) for each item:
   - `main`: `git fetch`, then compare `origin/main` with the server, because a fetch can fail without you noticing;
   - open pull requests, and what was merged in this session;
   - nodes that are not ready or are cordoned, firing alerts, and apps that are not `Synced` and `Healthy`;
   - freezes still in force, from `CLAUDE.md` and the last handoff.
4. **Give evidence for every claim.** Each "done" names its proof: a pull request, a comment, a query with its time, or test
   output. Otherwise write "not yet proven". Use only issue numbers that you saw in this session.
5. **List what exists only on this machine:** scratch files, worktrees, ignored files, port-forwards, background jobs. Put a
   short script that the next session needs in the file itself.
6. **Write the file:**
   - the title, when it was written and on which machine, and how it relates to the previous handoff;
   - **Start here:** the Git commands to get up to date, the identity check, and the exact sentence to say to Claude;
   - **State at sign-off:** blockers first;
   - **Done this session,** with evidence;
   - **Open:** the failure, the evidence, the suspected cause and how sure you are, the options and who decides;
   - **Next work,** in order, each with what "done" means;
   - **Dated checks,** and freezes still in force;
   - **Traps learned,** only new ones;
   - **Left on this machine.**
7. **Check for private data.** No secrets, tokens, recovery codes or personal addresses:

   ```sh
   grep -n -i -E 'token|password|secret_id|BEGIN|@[a-z0-9-]+\.[a-z]{2,}' <file>
   ```

   Names of paths may match. Values must not.
8. **Open the pull request.** Use a worktree from `origin/main`, not the shared checkout. Commit as `<bot>`, check that
   `ssh -T <bot-ssh-host>` greets `<bot>`, and push to `<bot-remote>`. Put the blockers and the first next step in the
   description. Never merge it.
9. **Report in chat:** the link, what is unfinished, and the sentence to type on the other machine.

## Traps

- **Writing down the expected result of a check that is still running.** A re-test that "should pass" can fail, and then the
  whole handoff is wrong. Wait, or mark it as unfinished.
- **A handoff for one topic that does not say so.** The next session then takes everything else for done.

## Boundaries

No merges, no live changes and no cleanup on the other machine's behalf. The handoff records state; the issue tracker stays
the source of truth.
