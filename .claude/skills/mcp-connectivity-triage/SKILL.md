---
name: mcp-connectivity-triage
description: "Use when Claude cannot reach an MCP server, MCP tools are unavailable, or the pod is healthy but tools fail: diagnose workstation endpoints, dead port-forwards, MCP transport and catalog, backend networking and authorization without changing anything."
---

# MCP connectivity triage

## When to use

An MCP server that runs in the cluster does not answer, or answers with errors. A healthy pod, a listening port, HTTP 200
and a visible tool list each prove one step only, not that a tool call works from end to end.

It assumes that the servers run in Kubernetes and that the workstation reaches them through `kubectl port-forward` or an
ingress. Clients inside the cluster use another path and may still work.

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers); find them with
your client's tool search.

- `mcp-k8s`: `list_pods`, `get_workload_health`, `get_pod_logs`, `list_events`, for the affected server only.
- `mcp-argocd`: `get_app`, `get_app_resource_tree` for its Application.
- Your client's MCP configuration (`.mcp.json` for Claude Code), and whatever starts your port-forwards.
- One harmless, small read on the affected server, chosen from its real tool list.

## Procedure

1. **Endpoint.** Note the server's name, URL, port, the client's error and the time. Compare the client's configuration
   with the forwards you actually run. Check that the client has approved the project's MCP servers. Change no trust
   setting here.
2. **Forward.** See who is listening, without touching the process:

   ```sh
   lsof -nP -iTCP:<port> -sTCP:LISTEN
   ps -o pid,lstart,command -p <pid>
   ```

   Confirm that it is `kubectl`, with the right namespace, Service, port and context. ⚠️ A forward can keep listening after
   its pod is gone. Read a supervisor's log in small, cleaned excerpts. Never print the environment or a kubeconfig.
3. **Transport, catalog, backend: three separate results.** The tool list can be cached, so it proves nothing about the
   backend. Make one real call to the endpoint. For a server without sessions, such as the ones linked above:

   ```sh
   curl -sS --noproxy '*' --max-time 5 --max-filesize 1048576 \
     -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
     -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"<tool>","arguments":{}}}' \
     -o <scratch-file> -w '%{http_code}\n' http://127.0.0.1:<port>/mcp
   ```

   It passes only with HTTP 200, a JSON-RPC reply with the same `id`, no `error`, `isError` not true, and content that is
   not itself an error message. An empty list can be a valid answer. Read the file for those fields only, then delete it.
   A failure here does not yet tell you whether the transport or the backend failed.
4. **Server and network.** Look at the affected pod, its recent logs and events. If the diagnostic servers are down too, use
   read-only `kubectl` with an explicit context, namespace and `--request-timeout`. No `exec`, no new port-forward.
   - Healthy pod, but localhost fails: the problem is on the workstation's path.
   - The tool list works, but the call fails: look at the backend, a NetworkPolicy or the credential.
   - DNS, TLS, "connection refused" and a timeout are four different findings.
5. **Authorization.** A public endpoint that answers does not prove that the credential works. Vault's seal status, for
   example, needs no login. Test with a small read that does need one, such as `mcp-vault` `list_policies`. Tell an
   expired or invalid identity apart from a valid one without permission. Do not read the credential to find out.

## Output

Per endpoint: name, Service and context, time, who listens, transport result, catalog result, the one backend read and its
result, whether an authenticated read worked, and what is blocked or unknown. Name which of these it is: listening but
dead, catalog without backend, reachable but not authorized, or healthy pod with a broken workstation path.

If it starts working while you look, a supervisor may have restarted the forward. Compare the times, and do not claim a
repair.

## Boundaries

Diagnosis only. Do not kill, restart or install forwards, change Kubernetes, grant permissions, turn off TLS checks, or
read credentials. If access is missing, report that and stop.
