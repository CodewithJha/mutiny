# Governance

Mutiny is a small project with one lead maintainer and a growing group of
outside contributors. This document writes down how the project is actually run
today, so contributors and anyone evaluating the project know what to expect.
It will change as the project grows; changes to it go through a normal pull
request.

## Roles

**Contributors** are anyone who opens an issue, reviews a pull request, answers
a question in Discussions, or lands a change. No sign-up is needed.

**Maintainers** (listed in [MAINTAINERS.md](./MAINTAINERS.md)) can merge pull
requests, triage issues, cut releases, and handle security reports. Today the
lead maintainer is the only maintainer and the owner of every path in
[`.github/CODEOWNERS`](./.github/CODEOWNERS).

## How decisions are made

- **Day-to-day changes** (bug fixes, tests, docs, adapter work that stays inside
  the existing `TargetAdapter` port) are decided in pull request review. A pull
  request merges after CI passes and a maintainer has reviewed it. `main` is
  protected against force pushes and deletion, and those rules apply to
  admins too.
- **Larger changes** (new adapters, changes to Core contracts, the policy
  language, regression file format, or Hosted's security model) start in
  [Discussions](https://github.com/CodewithJha/mutiny/discussions) or an issue
  before code is written. Accepted architectural decisions are recorded as ADRs
  in [`docs/DECISION_LOG.md`](./docs/DECISION_LOG.md); an ADR is superseded by a
  new ADR, never rewritten.
- **Scope** is set by [`docs/ROADMAP.md`](./docs/ROADMAP.md) and the
  [Roadmap to v1.0](https://github.com/CodewithJha/mutiny/issues/11) issue.
  Anyone can propose a roadmap change through an issue.
- When there is disagreement, the maintainers try to reach consensus in the
  thread. If that does not happen, the lead maintainer makes the call and writes
  down the reasoning in the issue, pull request, or ADR.

## Becoming a maintainer

There is no fixed quota. A contributor can be invited to become a maintainer
(starting with triage rights, then write access to specific paths in
`CODEOWNERS`) after a track record of:

- several merged, non-trivial pull requests,
- helpful reviews or answers to other contributors, and
- following the [Code of Conduct](./CODE_OF_CONDUCT.md) and the safe
  contribution rules in [SECURITY.md](./SECURITY.md).

Any maintainer can propose a new maintainer; the lead maintainer confirms. A
maintainer who is inactive for six months may be moved to an emeritus list
after being asked, and can return at any time.

## Releases

Releases follow [docs/PUBLISHING.md](./docs/PUBLISHING.md): versions of the
published packages move together, the release artifact gate in CI must pass,
and notes come from [CHANGELOG.md](./CHANGELOG.md). Publishing to PyPI runs
from the `Publish to PyPI` workflow when a GitHub Release is published.

## Security

Vulnerabilities are handled privately through GitHub Security Advisories as
described in [SECURITY.md](./SECURITY.md). Fixes land on `main` first.

## Funding

Money from GitHub Sponsors or programs that support open-source maintainers is
spent on running the project: CI minutes, LLM API usage for live fuzz runs and
adapter testing, and hosting for the optional Hosted demo. Funding does not buy
roadmap priority or merge rights.

## Code of Conduct

Everyone taking part follows the [Code of Conduct](./CODE_OF_CONDUCT.md).
Reports go to the lead maintainer as described there.
