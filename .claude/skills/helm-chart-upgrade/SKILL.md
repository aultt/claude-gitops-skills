---
name: helm-chart-upgrade
description: "Use when planning or preparing a major or breaking Helm chart upgrade in a GitOps repo: stages at upstream breaking releases, old-vs-new helm template diffs with your values, live CRD schema checks, ArgoCD prune and rename risks, promtool for both Prometheus majors, rollback points and post-merge verification."
---

# Helm chart upgrade (staged majors)

## When to use

- "Upgrade `<chart>` to the next major", "we are several majors behind", or a release that renames metrics, values or
  objects, even when its number looks like a minor.
- Not for a routine patch or minor bump: a render diff and a vulnerability scan are enough there.

It assumes an ArgoCD Application with an external chart (`targetRevision`) and your values in Git (a `$values` source).

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers); find them with
your client's tool search. Report a missing tool as UNKNOWN.

- `mcp-argocd`: `get_app`, `get_app_diff`, `get_app_resource_tree`, `get_app_sync_history`.
- `mcp-prometheus`: `list_targets`, `list_rules`, `list_alerts`, `query`.
- `mcp-k8s`: `list_pods`, `get_workload_health`, `list_events`.
- `mcp-gitea`: `get_issue`, `get_pr`, `get_pr_status_checks`, `get_file`.
- Local and read-only: `helm template`, `kubeconform`, `promtool`, `amtool`, `kubectl get crd <name> -o yaml`, `git diff`.
- Writes go through a branch pushed as `<bot>` and a pull request.

## Procedure

1. **Know where you are.** Read the Application, the chart's README and the open issue. Note the current pin, the target
   and the live version. Read the upstream upgrade notes of every release in between. If you cannot reach them, say so.
2. **Put the stages at upstream's breaking releases.** Group majors that only change CRDs. Give each change in behaviour
   its own stage, and the riskiest its own pull request. Prefer the last release of a line when it is the lowest version
   you can roll back to. Write the plan in the issue.
3. **Render both versions with your values**, in a scratch folder and never in the repo:

   ```sh
   helm template <app> <chart> --repo <url> --version <old|new> -f <values.yaml>
   ```

   Use the Application's release name and the cluster's Kubernetes version (`--kube-version`). Compare object by object,
   and explain every difference that is not an image tag or a chart label: renamed values, new or missing objects, pod
   changes that cause a restart, RBAC, probes, security settings, and metrics that your rules and dashboards use. Run
   `kubeconform` on the new render.
4. **Check the CRDs against the live cluster.** "The new CRD only adds fields" is not enough. Check each rendered custom
   resource against the **live** CRD. If a field is missing, ArgoCD can stop at `field not declared in schema` and apply
   nothing. Plan to apply the new CRDs right **after** the merge: before it, self-heal can put the old ones back.
   `/argocd-sync-trap-triage`, trap C, has the command. It is a live write, so the operator runs it.
5. **Look for renames.** An object with a new name or kind is created, and the old one is deleted in the same sync. Renamed
   alert rules restart their `for:` timer. A renamed workload can mean an outage: see trap B in the same skill.
6. **Render the old chart with the new values too.** In an app-of-apps, the chart version reaches the cluster when the
   *parent* app syncs, but the values can follow `main` directly. Just after the merge, ArgoCD can sync the **old** chart
   with the **new** values. If that render breaks, keep the old value for one more pull request. ⚠️ A hook Job that cannot
   pull its image never counts as failed, so the sync hangs. `argocd app terminate-op` ends it (operator).
7. **For Prometheus, test the rules with both majors.** Run `promtool check rules` from the old and the new version on
   every rendered rule, and `amtool check-config` on the rendered Alertmanager config. ⚠️ Check that the tool is real:
   `promtool --version` must show a build, and a rule you break on purpose must fail.
8. **Write down the way back.** In the pull request and the README: the version to go back to, and any point of no return,
   such as a new on-disk format. Before a one-way stage, the operator takes a snapshot. ⚠️ A chart can also check the
   Kubernetes version at run time, in a hook. No render shows that, so read the release notes for the minimum version.
9. **One stage per pull request.** Add files by path, and update the README and changelog in the same commit.
10. **Verify after the operator merges.** The app is Synced and Healthy at the new revision, pods have rolled, scrape
    targets are up under the names your alerts use, rules evaluate without errors, and the application passes its own
    functional check.

## Output

Per stage: versions, the explained render diff, the CRD result, renames and deletions, tool results with tool versions, the
rollback point and the checks to do after the merge. Report CI and live results separately. Mark what nobody observed as
UNKNOWN.

## Boundaries

- Claude never merges and never pushes to a protected branch.
- A live `kubectl apply`, `helm upgrade`, `argocd app sync` or snapshot needs the operator's approval each time.
- No skipped stages and no automatic merge of a major.
