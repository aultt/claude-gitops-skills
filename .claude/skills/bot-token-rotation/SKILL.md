---
name: bot-token-rotation
description: "Use when asked to Rotate a Gitea bot token, replace or revoke a leaked token, check which Gitea access tokens are in use or stale, or prove that a token swap worked: inventories tokens and their last use, maps each to its consumers, prepares the operator's create, propagate and delete steps, and proves from updated_unix, not from a green workflow, that the new token is the one in use."
---

# Gitea bot token rotation

## When to use

- A bot's token leaked, or it is due.
- "Which Gitea tokens are live?", "is the old one still used?", "can I delete it?"
- After the operator swapped one: check it, and prepare the delete.

It assumes Gitea in Kubernetes with a PostgreSQL database, tokens in Vault, and External Secrets Operator (ESO) copying
them into Secrets. The examples use a CloudNativePG cluster `gitea-db` in namespace `gitea`, and `deploy/gitea`. Adapt the
names. One bot per job works best: a token then has one purpose, and its last use means something.

**If a token leaked,** decide first whether you can wait for the overlap below. If not, delete it now and accept that its
consumers fail until the new one is in place.

## Tools

- `kubectl exec` into the database with `psql`, for reads. ⚠️ `exec` is powerful and the guard hook does not judge it, so
  let the operator approve each one.
- `mcp-k8s` `list_external_secrets`, or `kubectl get externalsecret -A -o json`, to find who reads a Vault path.
- `mcp-vault` `list_secret_paths`, to check that a path exists. It returns no values.

Server names are from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers).

## Procedure

1. **Inventory.** Note the time (UTC). Never select `token_hash`, `token_salt` or `token_last_eight`:

   ```sh
   P=$(kubectl -n gitea get pods -l cnpg.io/cluster=gitea-db,role=primary -o name)
   kubectl -n gitea exec "$P" -c postgres -- psql -X -d gitea -At -F' | ' -c "
     SET default_transaction_read_only = on;
     SELECT u.lower_name, t.name, t.scope,
            to_char(to_timestamp(t.created_unix) AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI'),
            to_char(to_timestamp(t.updated_unix) AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI')
     FROM access_token t JOIN \"user\" u ON u.id = t.uid
     ORDER BY u.lower_name, t.updated_unix DESC;"
   ```

   `updated_unix` moves each time the token signs in. Two tokens for one purpose mean an unfinished rotation. Before you
   call one stale, know how often its consumer runs: a weekly job looks idle for six days, and a pull secret is used only
   when a node pulls an image.
2. **Map the token to its consumers.** Find every ExternalSecret that reads its Vault path, then how each Secret is used:

   | Used as | Picks up a new value |
   |---|---|
   | environment variable | only when the pod restarts |
   | mounted file | after about a minute, if the application reads the file again |
   | `imagePullSecrets` | at the next image pull |
   | ArgoCD repository credentials | without a restart |
   | Flux `secretRef` | at the next reconcile |
   | Gitea Actions secret | at the next run that uses it |

   Some tokens are not in Vault: Actions secrets, and tokens on a workstation. List them too.
3. **Prepare the new token (operator).** Name it `<purpose>-<YYYYMMDD>`, so that old and new are easy to tell apart. Save
   this as a script. The value goes to Vault without being shown or written to a file:

   ```sh
   set -euo pipefail
   TOKEN=$(kubectl exec -n gitea deploy/gitea -c gitea -- gitea admin user generate-access-token \
     --username "$BOT" --token-name "$NAME" --scopes "$SCOPES" --raw | tr -d '\r\n')
   [ "${#TOKEN}" -eq 40 ] || { echo "that is not a token: nothing was stored" >&2; exit 1; }
   printf '%s' "$TOKEN" | vault kv patch "$KV" token=- >/dev/null
   unset TOKEN
   ```

   The length check keeps an error message, or nothing at all, out of Vault. `kv patch` keeps the path's other keys;
   `kv put` would drop them.

   Give it the smallest scopes that its consumer needs. Three traps:
   - `write:repository` does not cover issues. They need `read:issue` or `write:issue`.
   - `GET /user` needs `read:user`. A client that checks who it is fails without it.
   - Scopes do not give access to a repository. The bot's **team** must also have the unit, such as Actions or Packages.
4. **Propagate (operator).**

   ```sh
   kubectl -n "$NS" annotate externalsecret "$ES" force-sync="$(date +%s)" --overwrite
   kubectl -n "$NS" rollout restart deploy/<consumer>    # only for environment variables
   ```

   Note the time of the sync.
5. **Prove the swap.** Run step 1 again after every consumer has had a reason to call Gitea. It passes when:
   - the new token's `updated_unix` is **later** than the sync, and keeps moving;
   - the old token's has **not** moved since, for longer than the slowest consumer's interval;
   - the consumers log no 401 or 403.

   ⚠️ A green workflow or a Ready pod is not proof. A workflow can pass without calling Gitea, and a pod can stay Ready
   while every call fails.
6. **Delete the old token (operator).** Gitea lets only the account itself manage its tokens, with its password. If the bot
   has an unknown random password, set a temporary one, delete, and randomize it again. Save this as a script:

   ```sh
   set -eu
   g() { kubectl exec -n gitea deploy/gitea -c gitea -- gitea "$@"; }
   pw() { python3 -c 'import secrets; print(secrets.token_urlsafe(32))'; }
   trap 'g admin user change-password --username "$BOT" --password "$(pw)" --must-change-password=false >/dev/null' EXIT
   TMP=$(pw)
   g admin user change-password --username "$BOT" --password "$TMP" --must-change-password=false >/dev/null
   printf 'user = "%s:%s"\n' "$BOT" "$TMP" | curl -sS -K - -o /dev/null -w '%{http_code}\n' \
     -X DELETE "<git-url>/api/v1/users/$BOT/tokens/$OLD_NAME"   # expect 204
   ```

   ⚠️ The temporary password is briefly visible in the process list, on your machine and in the Gitea pod. That is why the
   script replaces it at the end, even after an error. It does not work for an account with two-factor sign-in.
   Run step 1 again: the old row is gone, and the new token still moves.
7. **Record** the token's name, scopes, proof times and delete time. Never a value or a hash.

## Output

Per token: account, name, scopes, created, last used, Vault path, consumers, and a verdict: **in use**, **idle overlap**,
**stale** or **unknown consumer**. Then the operator's next commands and the time of observation.

## Boundaries

- Claude reads and prepares. Creating, storing, syncing, restarting, password changes and deleting are the operator's steps.
- Never print, log or save a token, its hash, its salt or its last characters. Never read the Vault path or the Secret.
- Never create a token for a person's account, and never widen a scope or a team beyond what the consumer calls.
