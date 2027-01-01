---
name: gitea-ci-diagnosis
description: "Use when asked Why is the PR red, which Gitea CI step failed, was it a flake, or did the image build and deploy: diagnoses Gitea Actions checks, exact-head runs, failed steps, dependency flakes, skipped tests, baseline faults and build-to-deployment gaps without changing anything."
---

# Gitea CI diagnosis

## When to use

- "Why is this pull request red?", "which CI step failed?", "was that a runner flake?"
- "CI is green, but did the image build and deploy?", "did those tests actually run?"

For **Gitea Actions** only. Do not use the `gh` CLI, the GitHub API or a GitHub MCP server for a Gitea repository.

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers); find them with
your client's tool search. Report a missing tool as UNKNOWN.

- `mcp-gitea`: `get_pr`, `get_pr_status_checks`, `list_action_runs`, `get_run_jobs`, `get_job_logs`, `get_file`.
- For a deployment question: `mcp-argocd` `get_app`; `mcp-k8s` `list_pods`, `get_workload_health`.
- Local Git, and the repository's existing test commands.

## Procedure

1. **Bind the target.** Read the pull request and its checks. Note the number, head and base SHA, required checks and the
   time (UTC). The checks must belong to this exact head. An old or missing check is UNKNOWN, not a pass.
2. **Find the run.** Use `list_action_runs` with the workflow file, branch and event. Match `head_sha`, attempt and time. A
   push build on `main` is not the pull request's run.
   ⚠️ Pass the run's internal `id` to `get_run_jobs`, not its `run_number`. If `more_available` is true, raise the limit
   before you say "there is no such run".
3. **Look at the steps before the logs.** Find the first step that failed with real work in it. A `conclusion` of `null` on
   a running job means pending, not failed. Keep cancelled, skipped and never-started steps apart.
4. **Read only the failed job's log**, with a limit (`max_chars`). Quote the error, never an environment dump. Check
   `truncated`: the end of a log can miss the cause. If the log is missing or masked, the cause is UNKNOWN.
5. **Read the workflow at that SHA** with `get_file`, not today's version. Check its path filters and conditions. For what
   the branch changed, use `git diff --name-only "$BASE...HEAD"` (three dots).
   ⚠️ Gitea runs a pull request on the **branch head**, not on a merge with the base. A failure that `main` has fixed since
   can still show here, and a green check does not prove that the merged result works.
6. **Classify, with evidence:**

   | Class | Evidence |
   |---|---|
   | Code error | a test, render or lint step fails on something this branch changed |
   | Infrastructure or dependency flake | DNS, TLS, registry 429/502, package mirror or runner start-up fails before the tests; the same SHA passed elsewhere |
   | Skipped or never run | a condition was false or a script ended early; a green job does not prove that the tests ran |
   | Baseline fault | the same smallest test fails on a clean checkout of the base, with its SHA noted |
   | Deployment gap | the image was published, but Git or the cluster still has the old one |

7. **For an image question, follow the whole chain:** the image was selected, built **and** pushed; the pin in Git changed;
   ArgoCD ran a sync after that merge; the running pod's `imageID` is that digest; the application works. Each link needs
   its own evidence. A successful build is not a deployment.

## Output

Pull request and head, workflow, run `id`, attempt and time, the failing job and step, the quoted error, class, confidence,
unknowns and the smallest next check. Report CI and deployment separately. Recommend; do not act.

## Validation

- "Tests pass" needs the step's output: how many ran, and how many were skipped.
- To reproduce, first check that the interpreter and its packages work, then run the smallest test. A broken environment is
  not a broken test. A local pass is not a live one.
- Do not reset the operator's working tree to get a baseline. Use a separate worktree.

## Boundaries

Diagnosis only: no edits, reviews, comments, labels, reruns, dispatches, syncs or restarts, and no credentials. Do not
switch to a tool that can write because a read is missing.
