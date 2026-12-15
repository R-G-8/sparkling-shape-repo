# Retrospective

## What went well

- **We shipped the whole backlog.** All nine user stories, from accounts to
  Trending and the watch personality, closed through pull requests with
  tests.
- **Guardrails early paid off later.** CI with lint, unit and browser tests
  became a required check on `main`, and production only moves through the
  **Promote to production** workflow. When `main` went red on 9 December, CI
  caught it before anything reached production.
- **We measured instead of assuming.** The evaluation sets put numbers on
  both AI prompts (recommendations 75% → 88%, personality 9/16 → 16/16), and
  the 1,000-user test counts queries as well as timing them.
- **Reviews found real bugs.** The after-the-fact reviews of
  [#17](https://github.com/R-G-8/sparkling-shape-repo/pull/17) and
  [#24](https://github.com/R-G-8/sparkling-shape-repo/pull/24) caught that
  failed AI calls didn't count toward the daily limit and that titles in
  non-Latin scripts were dropped; [#30](https://github.com/R-G-8/sparkling-shape-repo/pull/30)
  fixed both.

## What we would do differently

- **Require a review, not just passing checks.** Several pull requests merged
  within minutes of opening, some with no review at all, even after Kyle's
  Sprint 2 feedback. We would turn on "require one approval" for `main` in
  Sprint 1, so the habit doesn't depend on deadlines.
- **Assign work before starting an agent.** In Sprint 4 two Claude Code
  sessions built Trending at the same time and one session's work was thrown
  away. An owner on each issue, set on the board first, would have prevented
  it and spread the work more evenly across the team.
- **Keep testing off production.** By 9 December our own visits had put
  hundreds of impressions on production's A/B page. Testing on staging from
  the start would have avoided the cleanup.
- **Use the real model and real data sooner.** Our worst bugs (the
  "Stranger Things 4" grouping, accented titles, Markdown in the personality)
  only showed up on real input. We should have run an evaluation set from the
  first AI pull request.

## How working with AI agents changed

In Sprint 1 we treated Claude Code as an implementer: we gave it the written
rules and had it turn each one into a test. By Sprint 2 we saw that tests an
agent writes from its own examples only check what it already expects: the
"Stranger Things 4" grouping bug passed every test and only showed up on a
real Netflix file. In Sprint 3 we started asking it for cases meant to
*break* the feature, which found the accented-title bug, and we learned to
check its fixes for what they break. By Sprint 4 our job was mostly deciding
what evidence counts: measure before optimising, reproduce a flaky failure
before fixing it, and score the real model before changing a prompt. The
agent writes most of the code; we decide what has to be true before it
merges.
