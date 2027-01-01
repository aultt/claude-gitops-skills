---
name: argocd-sync-trap-triage
description: "Use when asked Why didn't my merge deploy, the app says Synced but nothing changed, a PostSync hook never ran, ArgoCD pruned or deleted something, an app is stuck at ComparisonError or OutOfSync after a chart bump, or before merging a rename, kind change or in-place adoption: read-only triage of ArgoCD hook, prune, CRD-schema and Delete=false traps, with the operator's sync prepared, not run."
---

# ArgoCD sync trap triage

## When to use

- "I merged it and nothing changed", "the app is `Synced` but the old value is live", "the hook didn't run", "why did
  ArgoCD delete X", "the app is stuck at `ComparisonError`".
- **Before merging** a pull request that edits only hook resources, renames an object, changes a workload's `kind`, moves
  objects between apps, or bumps a chart that ships CRDs.
- Not for an app that is simply unhealthy (crash loops, probes): use `/gitops-health-triage`. To plan a major chart
  upgrade, use `/helm-chart-upgrade`.

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers); find them with
your client's tool search. Report a missing tool as UNKNOWN.

- `mcp-argocd`: `list_apps`, `get_app` (status, revision, conditions), `get_app_diff` (live against desired; **hooks are
  not in it**), `get_app_manifests` (rendered desired state at a revision), `get_app_resource_tree`,
  `get_app_sync_history`, `get_operation_state` (last operation, with a result per hook).
- `mcp-k8s`: `list_events`, `list_pods`, `get_workload_health`, `get_configmap`, `get_custom_resource`,
  `list_custom_resources`.
- `mcp-gitea`: `get_pr`, `get_pr_diff`, `get_file`.
- Local and read-only: `git log/diff/show`, `helm template` into a scratch folder, `kubectl get … -o yaml`.

## Procedure

1. **Pin the app and the change.** Find the Application manifest (one source or several), the merged pull request, its
   merge SHA and the merge time. From `get_app` note the sync status, revision(s), health and conditions. Record the time
   of observation (UTC).
2. **Did a sync run after the merge?** Look in `get_app_sync_history` for an entry at the merge SHA with a `deployedAt`
   after the merge, and check `get_operation_state`.
   ⚠️ `Synced` at the new revision means only that Git and the *compared* live objects agree. It does not mean that an
   operation ran or a hook fired.
3. **Classify the trap** below and collect that trap's evidence.
4. **Prepare the remedy** for the operator: a manifest, a command or a pull request. Do not run it.

## The traps

### A. Hook-only change: no difference, no sync, no hook

ArgoCD leaves resources annotated `argocd.argoproj.io/hook` **out of its comparison**. When a pull request changes only a
hook Job or its ConfigMap, nothing is out of sync. Auto-sync has nothing to do, the hook never runs, and the app reads
`Synced` at the new revision with the old state still live.

- **Typical victims:** database migrations, model or user seeding, API keys and budgets written by a bootstrap Job.
- **Evidence:** the diff touches only files with the hook annotation; the history has no entry after the merge; the hook
  Job's last pod is older than the merge; `get_operation_state` shows the old hook results.
- **Proof that it is live is the effect, never the sync status:** the database row, the setting in the application, the
  grant. Name the read that proves it.
- **Remedy:** a **sync, not a refresh**: `argocd app sync <app>`. Without an ArgoCD login:

  ```sh
  kubectl patch application <app> -n argocd --type merge \
    -p '{"operation":{"initiatedBy":{"username":"<operator>"},"sync":{"revision":"<sha>","syncStrategy":{"hook":{}}}}}'
  ```

  An app with several sources needs `"revisions":["…","…"]`, one per source and in order, instead of `"revision"`.
- **Long-term fix:** a small ConfigMap that is *not* a hook and carries a hash of the hook's content. Every hook edit then
  makes a difference, and auto-sync runs the hook.

### B. Rename or kind change: the old object is deleted in the same sync

A new name or `kind` is a new object. The old one leaves Git, and `prune: true` deletes it **in the same sync**, without
waiting for the replacement to be Ready. Example: changing an ingress controller from a Deployment to a DaemonSet left
nothing listening for about 20 seconds, and probes missed it between two scrapes. `maxSurge` does not span two objects.

- **Before the merge:** render old and new (`get_app_manifests` at both revisions, or `helm template`) and list every
  `(kind, namespace, name)` that disappears. Each one is a deletion.
- **Afterwards:** `list_events` for the old object's deletion, the new pods' ready times, and the sync that did it.
- **Remedy:** add the new object first and remove the old one in a second pull request. Or put
  `argocd.argoproj.io/sync-options: Prune=false` on the old object in an earlier merge, then delete it by hand. For a
  Service, PVC, Secret or custom resource, first check what refers to it.

### C. `ComparisonError`: the live CRD is older than the chart

With server-side diff or apply, ArgoCD checks custom resources against the **live** CRD schema. If a new chart renders a
field that the live CRD does not have, the app reports `<field>: field not declared in schema` and nothing syncs.

- **Evidence:** the condition text from `get_app` (field and kind), and the live CRD (`kubectl get crd <name> -o yaml`)
  compared with the one in the chart.
- **Remedy, after the merge.** Before it, self-heal can put the old CRDs back. Dry run first, then:

  ```sh
  kubectl apply --server-side --force-conflicts --field-manager=argocd-controller -f <chart-crds-folder>/
  ```

  Then refresh the app.

### D. Moving objects to another app without recreating them

Mark the objects `argocd.argoproj.io/sync-options: Prune=false,Delete=false` in the old app first. Then one pull request
removes them there and adds them to the new app. ArgoCD tracks ownership in the `argocd.argoproj.io/tracking-id`
annotation (or a label, depending on its settings), and the new app's first sync rewrites it.

- **Evidence:** the tracking id names the new app, the UID is unchanged, the old app's resource tree no longer lists the
  object, and neither app shows it as out of sync.
- **Traps:** an old app with the resources finalizer (deleting that app deletes all it still tracks); an object that is
  protected on one side only; `ignoreDifferences` left behind in the old app. If both apps render the object, they take
  turns rewriting its tracking id.

### E. State that ArgoCD never compares

State that exists only inside a hook's script is invisible to the comparison, so drift never shows. ArgoCD's default
`resource.exclusions` can also leave out whole kinds, such as Endpoints and EndpointSlices: one in Git then merges
`Synced` and `Healthy` and changes nothing.

- **Evidence:** search the chart for hook annotations and for excluded kinds (`resource.exclusions` in `argocd-cm`), then
  compare the live object with Git. A difference while the app reads `Synced` is this trap.
- **Remedy:** use an object that ArgoCD does manage. For an external service, an `ExternalName` Service needs no Endpoints.

## Output

The app, merge SHA and time, and time of observation; the last operation (revision, start, finish, phase) and whether it
came after the merge; the trap (A to E, or none of these) with its evidence; what is live against what was intended,
proven by the effect; and the prepared remedy with what to check afterwards. Name the unknowns.

## Boundaries

- Read-only: no `argocd app sync`, no `kubectl patch` or `apply`. The operator runs the prepared commands.
- Propose changes to `syncPolicy`, `ignoreDifferences` or `resource.exclusions` as a pull request.
- Never report a change as live because the pull request merged or the app reads `Synced`.
