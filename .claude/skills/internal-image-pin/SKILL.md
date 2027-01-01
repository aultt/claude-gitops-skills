---
name: internal-image-pin
description: "Use when asked to Pin a rebuilt internal image, prepare a digest pin pull request, find the build for an exact commit, resolve a tag to a digest, compare vulnerabilities before and after, or verify that a rollout reached each workload."
---

# Internal image pin

## When to use

- A change to your own image was merged and built, and the new build must now reach the cluster.
- "Pin the rebuilt image", "which digest did that commit produce?", "is the new image really running?"

**Why pin a digest:** a registry tag can be overwritten. Anyone who can push to the registry could then change what runs
without a pull request. With `tag` and `digest` in Git, every change to what runs is a reviewed commit.

It assumes images built by Gitea Actions on a push to `main`, a Gitea registry, and pins in a Helm values file. For a red
build use `/gitea-ci-diagnosis`.

## Tools

Names are `server`: `tool` pairs from [homelab-mcp-servers](https://github.com/aultt/homelab-mcp-servers); find them with
your client's tool search. A missing tool is a gap to report.

- `mcp-gitea`: `get_pr`, `list_action_runs`, `get_run_jobs`, `get_job_logs`, `get_file`, `get_package_digest` (needs the
  `read:package` scope).
- `mcp-trivy`: `get_workload_vulns`, `compare_images`.
- `mcp-k8s`: `list_pods`, `describe_pod`, `get_workload_health`; `mcp-argocd`: `get_app`.

## Procedure

1. **Bind the commit.** The build runs on `main`, so the commit is the **merge commit**, not the head of the pull request.
   Note it, the image name and the digest that is pinned now. That digest is also your rollback.
2. **Find the build of that exact commit.** In `list_action_runs`, match `head_sha`, then pass the run's `id` to
   `get_run_jobs`. In the image's job log, confirm that:
   - the image was selected, built, tested and **pushed**. A log also repeats the script's text, so look for its output;
   - the operating system packages were really upgraded. ⚠️ A cached `apt-get upgrade` or `apk upgrade` layer ships old
     packages. Build published images with `--no-cache`, and check that the step does not say `CACHED`.

   No run for this commit, a later commit's run or a cached upgrade: stop and report it.
3. **Get the digest from two places.** From the push output, `<tag>: digest: sha256:<64 hex>`, and from
   `get_package_digest` for the same tag. They must match. For an image with several platforms, compare the index with the
   index, or your platform's entry with your platform's entry.
4. **Change the pin.** Set `tag` and `digest` wherever the values file names this image. Search the repository for the old
   digest to find tests and documentation that repeat it. Render the chart and count the workloads that use the new one.
5. **Compare vulnerabilities.** Before: the report of the running image (check its date, and that its digest is the running
   one). After: the same read once the new image runs. `compare_images` works on reports that exist, so it cannot judge an
   image that was never scanned. List what was fixed, what is new and what stays, by package and path. Look inside language
   packages too: pip, for example, carries its own copies of other libraries. Write "not verified" for anything not
   scanned. A forecast is not a result.
6. **Open the pull request** from a branch pushed as `<bot>`: digest, run and job, build evidence, what changed in the code
   since the last pin, vulnerabilities, rollout and rollback.
7. **Check each workload after the operator merges.** The proof is the `imageID` of every running pod, not a green workflow
   and not `Synced`. A CronJob gets the new image only with its next Job. Then repeat step 5.

## Output

Merge commit, run and job, upgrade evidence, the digest and both sources, files changed, vulnerabilities fixed, new and
remaining (or "not verified"), the rollback digest, and per workload: pod, `imageID` and time (UTC).

## Validation

- Every workload in the rendered chart names the new digest, and nothing in the repository still names the old one by
  accident.
- Read the pull request's head again before you report. A new commit makes the evidence old.

## Boundaries

- Claude never merges and never pushes to a protected branch. No reruns, syncs or restarts without approval. No registry
  credentials.
- Never pin a tag without its digest, a digest from another commit's build, or a build with a cached upgrade step.
