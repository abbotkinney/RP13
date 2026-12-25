# AI fix-dispatch workflow security review

> Status: rejected for mainline integration as of 2026-12-25. This is a source
> review of `ops/ai-fix-dispatch-v0.1`, not a claim that the workflow ran.

The workflow is intentionally not copied into `.github/workflows/` on main.

## Blocking findings

1. It triggers from `workflow_run` without restricting the completed run to a trusted, same-repository protected branch. A `workflow_run` workflow executes in the default-branch context with repository secrets and write-capable permissions; it must not consume untrusted pull-request logs without an explicit trust boundary.
2. It forwards failed workflow log excerpts to an external webhook secret. Logs can contain sensitive repository context and may include values that were not successfully masked. No approved destination, data-minimization contract, or redaction allowlist is enforced.
3. It requests `issues: write` and `actions: read` for a workflow whose core function is external log forwarding and issue creation. Permissions should be separated into narrowly scoped jobs and granted only after trusted-run validation.
4. The watched workflow name is `RP13 tests`, which does not match the current workflow names. The trigger may therefore be stale or silently ineffective.
5. The infrastructure-failure detector queries the check-runs annotations endpoint with a job ID; those identifiers are not interchangeable.
6. `gh label create ... || true` suppresses errors, which can leave issue classification incomplete while reporting success.

## Requirements before reconsideration

- Restrict processing to a same-repository run on an explicitly allowlisted protected branch and verify the source repository identity.
- Do not forward raw logs to a third-party endpoint. If external processing is ever approved, use an explicit redaction/allowlist policy and documented data handling.
- Separate issue creation from log retrieval and use the minimum token permissions per job.
- Use stable workflow IDs rather than display names and validate the correct check-run/job identifiers.
- Surface every failed action; do not mask errors with unconditional success fallbacks.
- Add tests for fork PRs, untrusted refs, missing secrets, malformed run IDs, rate limits, and redaction.

Until those conditions are met, keep the workflow disabled and the branch unmerged.
