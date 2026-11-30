# Sprint 3: Title details, friends, and a tested AI feature

## Sprint goal

Ranking gets context (a poster, overview and cast for each title), users can
find and follow friends, and the AI recommendations are measured by an
evaluation set, not just by eye. CI now lints, tests and drives a real browser
on every pull request.

## What shipped

Three pull requests:
[#22](https://github.com/R-G-8/sparkling-shape-repo/pull/22) closes
[#19](https://github.com/R-G-8/sparkling-shape-repo/issues/19),
[#23](https://github.com/R-G-8/sparkling-shape-repo/pull/23) closes
[#6](https://github.com/R-G-8/sparkling-shape-repo/issues/6), and
[#24](https://github.com/R-G-8/sparkling-shape-repo/pull/24) closes
[#5](https://github.com/R-G-8/sparkling-shape-repo/issues/5) and
[#7](https://github.com/R-G-8/sparkling-shape-repo/issues/7) and adds the
evaluation set and the CI work.

We also acted on Kyle's Sprint 2 feedback. A teammate reviewed
[#17](https://github.com/R-G-8/sparkling-shape-repo/pull/17), which had merged
without a review before the Sprint 2 deadline. We tried the AI with the real
key on staging ([#23](https://github.com/R-G-8/sparkling-shape-repo/pull/23)).
And we moved production's database off the free Render Postgres, which Render
deletes after 30 days, well before the A/B run
([#22](https://github.com/R-G-8/sparkling-shape-repo/pull/22)).

- **Production database on Neon**
  ([#19](https://github.com/R-G-8/sparkling-shape-repo/issues/19)).
  Production now has its own database, `numbawatchd_production`, in our Neon
  project, separate from staging's. We changed `DATABASE_URL` on Render and
  redeployed; `build.sh` created the tables and grader accounts. No data had
  to move.
- **See details about a title**
  ([#5](https://github.com/R-G-8/sparkling-shape-repo/issues/5)). Each title
  now has a page (`/titles/<id>/`) with its poster, year, overview and
  top-billed cast from [TMDB](https://www.themoviedb.org), plus what you've
  done with it (times watched, picks). The ranking cards show the poster and
  year too, and every title in My ranking links to its page. Answers are
  cached in Postgres (`TitleDetails`), "no match" included, so TMDB is asked
  once per title per month. If TMDB is slow, down or not configured, the title
  shows its name only, and we stop calling TMDB for two minutes so pages don't
  wait on timeouts. Tests mock TMDB.
- **Follow friends**
  ([#7](https://github.com/R-G-8/sparkling-shape-repo/issues/7)). `/people/`
  searches users by username (exact match first, then prefix, then contains)
  and lists who you follow. Follow and unfollow are one tap. A profile
  (`/people/<username>/`) shows a person's top ten titles in their ranked
  order, with follower counts. The seed command adds four demo people
  (`demo-ava` … `demo-dev`) with their own rankings, so there is someone to
  find; they have no password, and the admin grader follows them.
- **AI recommendations, finished**
  ([#6](https://github.com/R-G-8/sparkling-shape-repo/issues/6),
  [#23](https://github.com/R-G-8/sparkling-shape-repo/pull/23)). We tried it
  on staging with the course OpenRouter key as the admin grader: 10
  recommendations, each with a one-line reason, none from the watch history.
  The real run listed both "The Diplomat" and "The Diplomat: Season 2", so
  a trailing season ("…: Season 2") no longer makes a different title.
  [#24](https://github.com/R-G-8/sparkling-shape-repo/pull/24) adds two fixes
  from the evaluation set (below): accented titles now match ("Élite" and
  "Elite"), and seasons written without a colon or in another language
  ("Dark Season 3", "Élite Temporada 3") count as watched too. Sequels such
  as "Dune: Part Two" still count as new. The prompt also asks the model not
  to return a watched title under its original-language name.
- **Evaluation set for the recommendation prompt.** Eight made-up tastes
  (`recommendations/evals/cases.json`), from Korean thrillers to a new user
  who hasn't ranked yet. `python manage.py eval_recommendations` sends each
  through the production prompt and scores the reply with seven checks:
  enough items, enough left after cleaning, no watched titles, no watched
  titles under another name, no duplicates, short reasons, and reasons that
  name one of the user's favourites. It fails below an 80% pass rate. It also
  runs from **Actions → Recommendation evals**, with the course key as a
  repository secret.
- **CI: lint, tests, browser tests.** `.github/workflows/ci.yml` now has three
  jobs on every pull request: `lint` (ruff), `test` (checks, missing
  migrations, unit and integration tests on Postgres) and `e2e` (Playwright
  in Chromium against Postgres). All three are required checks on `main`.
- 126 automated tests, up from 79: 123 unit and integration tests and 3
  browser tests. All pass on Postgres and SQLite.

## What works on staging now

Staging: https://numbawatchd-staging.onrender.com

- [`/people/`](https://numbawatchd-staging.onrender.com/people/): search
  `demo` and follow someone; open a profile to see their top titles
- [`/rank/`](https://numbawatchd-staging.onrender.com/rank/): cards show a
  poster and year when `TMDB_API_KEY` is set on Render, and an "About" link
  to each title's page
- [`/rankings/`](https://numbawatchd-staging.onrender.com/rankings/): every
  title links to its details
- [`/recommendations/`](https://numbawatchd-staging.onrender.com/recommendations/)
  with the course OpenRouter key (tried as the admin grader)
- Still working: import, A/B page
  ([`/e1531ff`](https://numbawatchd-staging.onrender.com/e1531ff),
  [`/e1531ff/stats`](https://numbawatchd-staging.onrender.com/e1531ff/stats)),
  [`/healthz`](https://numbawatchd-staging.onrender.com/healthz)

Production: https://numbawatchd.onrender.com (promoted after the check on
staging).

| People search (phone) | A friend's profile (phone) | Ranking, details link (phone) |
|---|---|---|
| ![People search](img/sprint-3-people-phone.png) | ![Profile](img/sprint-3-profile-phone.png) | ![Ranking](img/sprint-3-rank-phone.png) |

## Working with our agents

We had Claude Code plan the evaluation cases as adversarial tastes, not
typical ones. Planning a Spanish-language case ("Élite", "Money Heist")
exposed a real bug: our title matcher removed accented letters, so "Élite"
became "lite" and a recommendation of "Elite" slipped past the
watched-titles filter. The agent's first fix for "another season of a watched
show" then treated "Part" and "Vol." as seasons too. That would have hidden
*Dune: Part Two* and *Kill Bill: Vol. 2* from someone who had seen the first
film. Checking the rule against real titles before committing caught it, so
we kept only season words and added a test for both sides. Lesson: asking
the agent for cases meant to break the feature found more than asking it to
test the code it had just written, but its fixes still need checking for
what they break. The real-key run on staging
([#23](https://github.com/R-G-8/sparkling-shape-repo/pull/23)) made the same
point: "The Diplomat" listed twice was a case none of our examples had.

A smaller one: the first browser test failed because it pressed the arrow key
before the ranking page's deferred script had loaded. The fix was to wait for
the page's `load` event, not to add a longer timeout, since a real user's
keypress always comes after the page loads. We ran the browser tests several
times in a row to check they are stable.

## Backlog changes for next sprint

- Sprint 4 commitment:
  [#8](https://github.com/R-G-8/sparkling-shape-repo/issues/8) trending among
  friends and everyone, with its "under a second with 1,000 users" criterion
  as our measured-performance item (seed 1,000 users, add indexes, check the
  queries), and
  [#9](https://github.com/R-G-8/sparkling-shape-repo/issues/9) the AI watch
  personality, reusing the OpenRouter client, the daily limit and an eval
  case or two.
- Before the A/B run: delete our own test visits from production's `Visitor`
  table, and check `/e1531ff/stats` reads zero.
- Done at the end of the sprint: `lint`, `test` and `e2e` are now required
  checks on `main`, so a failing pull request can't merge.
- Run the evaluation set with the course key after any prompt or model
  change, and record the pass rate in the pull request.
