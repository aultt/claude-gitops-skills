---
name: backup-protection-triage
description: "Use when asked 'Are volumes protected', 'failed backup', 'stale backup', or 'backup coverage' to interpret PVC protection, Velero content evidence, and separate CloudNativePG Barman recovery gaps without changing backup policy."
---

# Backup protection triage

## When to use

Check whether a workload's data is really backed up, or look into a failed or old backup. The point is to explain the
evidence. Coverage does not prove that a restore works.

It assumes Velero with file-system backup (Kopia), and optionally CloudNativePG (CNPG) with the barman-cloud plugin.

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers); find them with
your client's tool search. A missing tool or a truncated answer is a gap to report, not a reason to use a credential.

- `mcp-velero`: `list_schedules`, `list_backups`, `get_backup`, `list_storage_locations`, `list_restores`.
- `mcp-k8s`: `list_pvcs`, `list_pods`, `list_custom_resources`, `get_custom_resource`.
- `mcp-cnpg`: `cluster_status`, `backup_status`.
- `mcp-truenas`: `list_pools`, `list_snapshots`, `list_alerts`, if that is your storage.
- `mcp-prometheus`: `query`, `list_alerts`.

## Procedure

1. **Scope.** Note the namespace or workload, and how old a backup may be. Read the current freezes in `CLAUDE.md` and
   your backup runbook. Do not reuse counts or dates from documentation.
2. **Find the volumes and who uses them.** Read the PVCs and the pods that mount them now. Map each pod volume name to its
   claim. Finished pods do not count as users. Keep pending ones in, and say so. For each volume, name what protects it:
   Velero file-system backup, Barman, something else you have documented, or nothing because the data can be rebuilt.
3. **Apply Velero's own rules** before you call a volume covered:
   - namespace lists and label selectors on a schedule are matched against the **pod** that mounts the volume, not only
     against the PVC;
   - a paused schedule protects nothing;
   - exclusions name **pod volumes**, not claims. If two pods share a claim and one excludes it, look at the other;
   - a resource policy can skip the contents while the objects are still saved.
   If you cannot evaluate a selector, the volume is *unevaluable*, not covered.
4. **Look for evidence of contents.** Tie a recent backup to its schedule and storage location. Use the full name
   `backups.velero.io`: plain `backups` can mean CNPG's. Read phase, start and finish time, warnings and errors. Then read
   `podvolumebackups.velero.io` for the pod, volume, completion and bytes. A backup of objects only is not a backup of
   data. A failure on a scratch volume can sit next to complete data volumes: say which contents are affected. Judge local
   and offsite copies separately.
5. **Judge PostgreSQL on its own.** Excluding the data directory from file-system backup is right for a live PostgreSQL,
   but it does not prove that Barman works. With the plugin, `lastSuccessfulBackup` on the cluster can be out of date.
   Compare the `LastBackupSucceeded` and `ContinuousArchiving` conditions with recent completed `Backup` objects and with
   WAL archiving. Conditions alone do not prove a fresh base backup or point-in-time recovery.
6. **Add alerts and storage state** if they matter here. A snapshot is not a restore test, and a copy on the same machine
   is not an offsite copy.
7. **Classify each claim:** `covered`, `excluded`, `unmounted`, `uncovered` or `unevaluable`. Then add `restore-proven`,
   with the exact scope and date of the test, or `restore-not-proven`. Use the second when there is no restore evidence:
   a `Completed` restore object alone does not show that the application could read its data.

## Output

Per claim: who uses it, what it holds, what protects it, the evidence with its source and time, its class, the known gaps
and the next check to ask for.

## Validation

- Claim, pod, volume, schedule and backup really belong together.
- "Fresh" comes from the required recovery point, not from an old runbook.
- There is evidence of captured contents, not just a matching namespace or a quiet alert board.

## Boundaries

Read-only. Never read Secrets or credentials. Do not create backups, restores, snapshots or test Jobs, change retention or
exclusions, or delete anything. Each of those needs its own approval. If the tools cannot show the evidence, the gap stays
in the report.
