---
name: vault-approle-rotation
description: "Use when asked to Rotate a Vault AppRole SecretID, when a SecretID is about to expire, to check which SecretIDs are live or in use, or before destroying an old accessor: prepares the operator's rotation and proves from Vault's audit log that the new SecretID is the one logging in before the old one is destroyed."
---

# Vault AppRole SecretID rotation

## When to use

- A SecretID expires soon, or your rotation date has come.
- "Which SecretIDs are live?", "is the old one still used?", "can I destroy this accessor?"
- After the operator rotated: check it, and prepare the destroy step.

It assumes that the SecretID is in Vault's KV store, that External Secrets Operator (ESO) copies it to a Kubernetes
Secret, and that the workload logs in with it. Keep one table like this in your own runbook. The row is an example:

| Role | KV path | ExternalSecret | Consumers |
|---|---|---|---|
| `example-app` | `secret/example-app/approle` | `example-app-approle` in `example` | `deploy/example-app` |

List **every** consumer. One that is missing here keeps using the old SecretID, and nobody notices until it is destroyed.

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers); find them with
your client's tool search.

- `mcp-vault`: `list_approle_secret_ids` (accessor prefix, creation, expiry), `list_audit_devices`, `health`.
- `mcp-k8s`: `list_external_secrets`, `list_pods`, `get_pod_logs`.
- `kubectl -n vault logs`, read-only, for the audit log. This needs a `file` audit device that writes to `stdout`. A log
  tool that removes `secret_id`, as `mcp-loki` does, cannot do this step.

## Procedure

1. **Inventory.** Note the time (UTC). List the role's live SecretIDs: first 8 characters of the accessor, created, expires.
   Two means that an earlier rotation was never finished. Compare them with your runbook.
2. **See which one is used.** The audit log never shows a SecretID. It shows an HMAC, made with a salt per audit device, so
   the same SecretID always gives the same HMAC on one device. Count logins per role and HMAC. Only the active Vault node
   logs them, so read every pod (here three replicas named `vault-N`):

   ```sh
   for p in vault-0 vault-1 vault-2; do kubectl -n vault logs $p -c vault --since=2h 2>/dev/null; done \
     | grep '"type":"response"' | grep '"path":"auth/approle/login"' | python3 -c '
   import sys, json, collections
   c = collections.Counter()
   for l in sys.stdin:
       try: d = json.loads(l)
       except ValueError: continue
       role = (((d.get("response") or {}).get("auth") or {}).get("metadata") or {}).get("role_name", "?")
       sid = (d["request"].get("data") or {}).get("secret_id", "")[12:20]
       c[(role, sid, bool(d.get("error")))] += 1
   for k, v in sorted(c.items()): print(v, *k)'
   ```

   It prints 8 characters of the HMAC. A healthy role shows one HMAC and no errors. Workloads can log in rarely, so choose
   a window longer than the token's lifetime. ⚠️ `remote_address` can be a proxy in front of Vault. It does not tell you
   which pod logged in.
3. **Tie the HMAC to the stored value (operator).** The value goes through stdin, and only the hash comes back:

   ```sh
   set -o pipefail   # otherwise a failed read hashes nothing and still prints a plausible value
   vault kv get -field=secret_id "$KV" | vault write -field=hash sys/audit-hash/stdout input=- | cut -c13-20
   ```

   `stdout` is the audit device's path. Use the device that you read in step 2: each has its own salt. The result must match
   step 2.
4. **Rotate (operator).** Fill in the names; do not run this. The response is kept in memory, and only the accessor's prefix
   is printed:

   ```sh
   set -euo pipefail
   NEW=$(vault write -f -format=json "auth/approle/role/$ROLE/secret-id")
   field() { printf '%s' "$NEW" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][sys.argv[1]], end="")' "$1"; }
   field secret_id_accessor | cut -c1-8
   field secret_id | vault kv patch "$KV" secret_id=- >/dev/null
   unset NEW
   kubectl -n "$NS" annotate externalsecret "$ES" force-sync="$(date +%s)" --overwrite
   ```

   Save it as a script: pasted into a shell, `set -e` closes that shell at the first error. `kv patch` keeps the path's other keys; `kv put`
   would drop them. Restart consumers that read the value from an environment variable. Note the time of the sync.
5. **Prove the switch.** Repeat step 3, then step 2 with a window that starts after the sync. It passes when:
   - the new HMAC shows up without errors;
   - the old HMAC has **no** logins, over a period in which every consumer had to log in again;
   - each consumer in your table is healthy by its own check and logs no authentication errors.

   ⚠️ A Ready pod is not proof. It can hold a valid token from the old SecretID until that token ends.
6. **Destroy the old one (operator).** Only after step 5, and after at least two hours with both live:

   ```sh
   vault list "auth/approle/role/$ROLE/secret-id"     # full accessors: do not copy them into a file or a chat
   vault write "auth/approle/role/$ROLE/secret-id-accessor/destroy" secret_id_accessor="$OLD_ACCESSOR"
   ```

   Check that the role has one fewer, and that logins still work 15 minutes later.
7. **Record it.** In your runbook: date, new accessor prefix, expiry, and when to rotate next.

## Output

Per role: live SecretIDs (prefix, days left), the HMAC prefix in use with its login count, whether step 3 tied it to the
stored value, and a verdict: **in use**, **idle overlap** or **rotation due**. Then the operator's next commands and the
time of observation.

## Boundaries

- Claude reads and prepares. Creating a SecretID, `kv patch`, `audit-hash`, the annotation and the destroy are the
  operator's steps.
- Never print, log or save a SecretID, a RoleID, a full accessor or a full HMAC. Never read the KV path or the Secret.
- Do not change TTLs or policies here. A workload that runs in Kubernetes may not need AppRole at all: Vault's Kubernetes
  auth has no SecretID to rotate.
