## Change and scope

Problem, intended outcome, concrete changes, affected contracts and intentionally excluded work. One coherent outcome; related changes only. For firmware differential review, identify the exact last Stable and candidate and the downstream changes under review.

## PR structure

- Target branch / immediate parent (protected integration branch by default):
- Related/dependent PRs and native GitHub stack link/order, if applicable:
- Changed-file count (target ≤140; explain any justified exception):
- Why a separate PR is justified, or which existing scope is being extended:
- Superseded PRs and preservation evidence, if applicable (original heads, changed paths, evolved source, features and tests):

## Verification

Record the exact tested head/base revisions, commands, results, failures, skips and outstanding checks. Distinguish fixtures, local tests, built artifacts, hosted services and hardware evidence.

## Compatibility, rollout and recovery

Firmware profiles, kernel ABI, source pins, signed feed/package identity, configuration, build/cache implications and recovery instructions.

## Readiness and maintainer actions

- Remaining blockers, acceptance criteria and owner decisions:
- Merge strategy and dependent-PR follow-up, if applicable:

Keep this description current as scope, head, base, dependencies or evidence change. Preserve reviewer discussions. Keep secrets and private telemetry outside Git. Stay in draft until maintainer-approved readiness; merging, branch deletion, publication, deployment and live changes require separate explicit authorization.
