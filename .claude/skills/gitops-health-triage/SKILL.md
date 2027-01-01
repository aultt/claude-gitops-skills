---
name: gitops-health-triage
description: "Use when asked 'Check the cluster', 'cluster health', or 'what needs attention': bounded read-only health triage of a GitOps cluster (Kubernetes, ArgoCD, alerts, ExternalSecrets, certificates, Vault), with timestamped evidence, expected states and explicit unknowns."
---

# GitOps health triage

## When to use

- "Check the cluster and tell me what needs attention."
- "Give me cluster health, separating current faults from expected holds."
- "Is this ArgoCD degradation still real, or historical?"

It combines fresh readings from several systems for the operator. It does not replace monitoring, and it fixes nothing.

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers). Clients add
their own prefix, so find each tool with your client's tool search. A missing tool is a gap to report. It is never a
reason to fetch a credential, start a port-forward or switch to something with more access.

- `mcp-k8s`: `list_nodes`, `list_pods`, `list_argocd_apps`, `list_external_secrets`, `list_certificates`,
  `get_workload_health`, `get_pod_logs`, `list_events`.
- `mcp-prometheus`: `list_alerts`, `query`; `list_rules` and `list_targets` only for questions about rules or scrapes.
- `mcp-argocd`: `get_app`, `get_app_resource_tree`, `get_app_sync_history`.
- `mcp-vault`: `seal_status`, for health only.
- Only for a storage problem: `mcp-k8s` `list_pvcs`, `list_pvs`; `mcp-velero` `recent_failures`, `list_backups`,
  `get_backup`, `list_storage_locations`, `list_schedules`; `mcp-truenas` `list_pools`, `get_pool`, `list_alerts`.

Files in the repository show what is intended, not what is live.

## Procedure

1. **Scope and limits.** Record the start time (UTC) and the namespaces or apps asked about. Set a budget of 20 MCP
   reads, pagination included, and keep the last two to confirm the most serious finding. Read the current freezes in
   `CLAUDE.md`. Do not copy node, app or volume counts from documentation.
2. **Census.** Read nodes, pods, ArgoCD apps, ExternalSecret readiness, certificates, alerts and Vault's seal status.
   Run independent reads together. Start with summaries, not logs or resource trees. Derive totals from what came back.
   Note the time, the filters and whether the answer was complete. A truncated, failed or denied read is *incomplete*,
   never *clean*.
3. **Exceptions first.** Rank nodes and workloads that are not ready, failed secret syncs, failing or expiring
   certificates and firing alerts by impact.
   - Keep pending alerts apart from firing ones, and informational ones apart from both.
   - Compare an alert's `endsAt` and start time with now: one Alertmanager replica can show an alert after it recovered.
   - A PromQL query with no data does not mean zero problems. Check that the source exists, for example with `up`.
4. **Find the current object.** For the top three, use `get_workload_health` and `list_events` with a namespace filter.
   Take the pod name from the census, not from the alert, which may name a pod that is gone. Select the actual
   component: a proxy, its database and its cache often share one app label. Limit logs to 200 lines and one hour.
5. **Compare times with intent.** For an ArgoCD problem read `get_app`, then only the resource tree or history you need.
   Compare the Git revision with the revision, phase and finish time of the last operation.
   - `Synced` does not prove that a recent operation or hook ran: see `/argocd-sync-trap-triage`.
   - A restart total is not a failure rate. Compare event times with pod start times.
   - A renewed certificate on disk does not prove that the process loaded it.
6. **Classify and stop.** Separate current faults, expected states and holds, recovered problems, and unknowns. Stop when
   the evidence is enough or the budget is used, and say what was not looked at. A failed Job or an old artifact that
   was kept is not automatically something to clean up.

## Output

- `status`: `attention-required`, `no-current-fault-observed` or `incomplete`. A confirmed fault can go with incomplete
  coverage: say both.
- `time`: start and end in UTC, and the time of each observation.
- `scope`: what was checked, with filters and completeness.
- `findings`: the object, its class, the impact, the evidence (tool or metric, with its time), what is fact and what is
  inference, and the next read-only step.
- `unknown`: errors, missing data and anything skipped.
- `negative evidence`: the readings behind any "no fault" conclusion.

Running, Ready and Synced do not prove that something works. A passing probe proves only its own path at that moment.

## Boundaries

No changes of any kind: no restarts, syncs, silences, forced renewals, cleanup, `exec`, new probe scripts, issues or pull
requests. No Secret values and no full ConfigMap dumps. A recommendation is not permission to carry it out.
