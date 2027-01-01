---
name: public-release
description: "Use when asked to Publish something from this private repo, open-source a Terraform module, chart, MCP server, script or skill, make a sanitized public copy, or update one already published: inventories the source, builds a clean copy with fresh history, checks it for private values, and publishes only after the operator's explicit yes."
---

# Public release

## When to use

- "Publish X", "make a public version of this", or update a copy that is already public.

## Hard rules

- Nothing goes public without the operator's yes in chat. Before that they see the file list, what was removed, and the
  account, repository name, license and commit author. One yes covers one repository.
- Never publish the private repository's history, and never add the public host as a remote of it. Copy files to a new
  folder and run `git init` there.
- Never print a secret: report the file and the kind of secret.
- Read-only towards live systems. Never work around the guard hook.

## Procedure

1. **Inventory.** Read every tracked file, what it depends on, its diagrams and its ignored files
   (`git status --ignored`): state files and logs often sit next to the code. Find out whether it is live. Read its history
   too. Fix commits say where the documentation was wrong.
2. **Copy by allowlist.** Name the files to copy. Never copy the folder and then delete from it. Leave out variable files,
   state and logs.
3. **Clean the text, not only the secrets.** Look for addresses, domains, account and tenant ids, resource names, Vault
   paths, email addresses, issue numbers, host names, and names of employers or customers. Ask the operator to confirm who
   owns work that started at an employer. In examples use `example.com`, `203.0.113.0/24` and all-zero GUIDs.
4. **Make it true for a stranger.** A private environment hides things:
   - settings that a policy enforced must become code;
   - what another project owns becomes a required input without a default;
   - defaults that point at you become required, and the program must say clearly what is missing;
   - protection that came from your network is gone: bind to `127.0.0.1`, verify TLS, and say what the reader must add;
   - "read-only" must be true of the code. Remove write functions, do not just switch them off;
   - test data recorded from a live system holds real names and addresses. Make it up again, do not edit it line by line;
   - comments and documentation may no longer match. Check them against the code, not against each other.
5. **Render diagrams again** from the cleaned source, and look at the picture.
6. **Add and check.** README, license, `.gitignore`, tests, and a workflow that runs them. Then run the tests and:

   ```sh
   python3 -I .claude/skills/public-release/scripts/check_identifiers.py <public-copy>
   python3 -I .claude/skills/public-release/scripts/check_private_values.py <private-dir> <public-copy>
   gitleaks dir <public-copy> --redact
   ```

   - `check_identifiers.py` needs your own `private-identifiers.txt`, made from the example next to it. Exit 1 has hits to
     fix, 3 has hits to read by hand, 2 checked nothing. ⚠️ That file is itself private.
   - `check_private_values.py` looks for values from Terraform state and variable files. Harmless constants match too, so
     open each line. Exit 2 means that nothing was compared: report it as not run.
   - Both know only what they are given. Still read every file, and look at images by eye.
   - Package lock files can hold the address of a private package mirror.
7. **Ask, then publish privately first.** Get the file list from `git add -A -n .`. Set the commit author in the new
   repository only, because a global Git email may be a personal one. After the yes, commit and create a **private**
   repository. The guard hook refuses pushes to other remotes, so the operator pushes.
8. **Go public when it is green.** The remote head is your commit, and the workflow passed on it. After the operator
   changes the visibility, check without signing in: license, file count, commit author and images.
9. **Turn on secret scanning and push protection** at the host, and read the settings back. They find known key formats
   only, not addresses or names.

If a secret does get out, it has leaked. Tell the operator to rotate it first. Deleting the commit is not enough.

## What the README must say

1. What it is, and that it is a proof of concept if it is one. Warn if it was never deployed.
2. How it works, and where it stops: a "Do not assume | Because" table.
3. What has been tested: live (when, which version), offline only, or never. End with a row for the public copy itself.
4. What the reader needs, how to run it, what it costs and how to remove it.

Every claim needs a source: the code, a commit or documentation read now. "Deployed" is not "tested".

## Output

The repository and commit, file count, what was removed and changed, check results, and what was not verified.

## Boundaries

The operator gives the yes, pushes, changes the visibility and publishes any post about it.
