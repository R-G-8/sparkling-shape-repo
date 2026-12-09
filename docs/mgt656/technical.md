# Technical notes

## Technical-challenge items

- **Importing external data (Netflix history, TMDB title details):** users
  upload Netflix's `NetflixViewingHistory.csv` (up to 5 MB). We check the
  whole file before saving anything, so a malformed file saves nothing and the
  error names the bad row. We work out the date format (Netflix uses the
  account's locale), group episodes under their show, and save rows to
  Postgres, not disk. A unique constraint makes re-uploads add nothing.
  Since Sprint 3, each title's poster, overview and cast come from the TMDB
  API and are cached in Postgres (`TitleDetails`): found answers for 30 days,
  "no match" for 7. Network errors are never cached, and after one we stop
  calling TMDB for two minutes, so an outage doesn't make every page wait for
  a timeout; titles then show their name only. Files: `library/importers.py`,
  `library/tmdb.py`, `library/details.py`, `library/tests/test_import.py`,
  `library/tests/test_details.py`. To see it: log in, upload the sample file
  linked on the Netflix page, then open `/rank/` or any title in My ranking
  (needs `TMDB_API_KEY`).
- **Structured LLM output that drives app behaviour, with an evaluation
  set:** the recommendations page asks OpenRouter for JSON that follows a
  schema (`RESPONSE_SCHEMA`). Before saving, the server checks every item: it
  drops titles already in the user's history (accents, punctuation, titles in
  any script, and other seasons of a watched show included), drops duplicates,
  cuts reasons to one line, and needs at least five usable items. Each user
  gets a set number of LLM calls per day (`RECOMMENDATIONS_DAILY_LIMIT`), shared
  with the watch personality (#9, `recommendations/personality.py`: a nickname and
  a short description from the user's top titles, saved in `WatchPersonality` and
  shown on their profile, so page views never call the LLM); every
  call counts, including failed ones (`RecommendationAttempt`), and every
  failure shows a friendly message. The API key stays on the server. The evaluation set
  (`recommendations/evals/`) runs eight made-up tastes through the production
  prompt and scores each reply with seven deterministic checks; it fails
  below an 80% pass rate. The first run with the course key passed 6/8 (75%):
  reasons named genres instead of the user's titles, because the prompt asked
  them to name "what the user liked". After the prompt asked for a title by
  name, it passed 14/16 (88%, each case twice) on
  `anthropic/claude-haiku-4.5`. Files: `recommendations/openrouter.py`,
  `recommendations/services.py`, `recommendations/evals/`,
  `recommendations/tests/`. To see it: `/recommendations/` with
  `OPENROUTER_API_KEY` set; `python manage.py eval_recommendations`, or
  **Actions → Recommendation evals**.
- **CI with end-to-end browser tests:** `.github/workflows/ci.yml` runs three
  jobs on every pull request and every push to `main`: `lint` (ruff, rules in
  `ruff.toml`), `test` (`manage.py check`, missing migrations, the unit and
  integration tests on Postgres) and `e2e` (Playwright in Chromium against
  Django's live server and Postgres). The browser tests (`e2e/test_browser.py`)
  sign up, import the sample file, rank by click, arrow key and swipe, open a
  title, get recommendations, follow a friend on a phone-sized screen and see
  them on Trending, and
  check the A/B page counts one impression and one click. They fail on any
  JavaScript error. All three jobs are required checks on `main` (branch
  protection), so a pull request can't merge until they pass.
- **CD with a deliberate promote step:** merging to `main` deploys staging
  automatically. Production deploys the `production` branch, which moves only
  when someone runs **Actions → Promote to production**
  (`.github/workflows/promote.yml`). The workflow only promotes a commit on
  `main` whose CI passed. It only fast-forwards, so production never runs a
  commit that isn't on `main`. Setup is in the README.
- **Health check:** `/healthz` returns `{"status": "ok"}` when the app and
  database respond, otherwise 503. Render uses it as the health check for both
  services.

- **Measured performance (Trending, #8):** `/trending/` ranks titles by how
  many people (your friends, or everyone) have them in their personal top 10.
  One SQL query does it for either tab: a window function
  (`ROW_NUMBER() OVER (PARTITION BY user …)`) numbers each person's ranked
  titles, and the outer query counts fans per title. So the page runs a fixed
  number of queries however many users there are (3 for Everyone, 4 for
  Friends, which also names the friends). It shows only TMDB posters already
  cached, so it never waits on TMDB. `seed_crowd` creates 1,000 users with
  15–40 ranked titles each; staging gets them on every build from `main`
  (production doesn't). Measured with `python manage.py time_trending` on
  Postgres 16 with 1,006 users and 22,125 ranked rows, as a user who follows
  1,004 people:

  | | Query time (median / worst of 20) | Whole page (median of 10) | Queries |
  |---|---|---|---|
  | Everyone | 13 ms / 18 ms | 21 ms | 3 |
  | Friends | 38 ms / 39 ms | 47 ms | 4 |

  `EXPLAIN ANALYZE` showed the existing per-user index feeding an incremental
  sort (15 ms). We tried an index in the window's exact order
  (`user, rating DESC, wins DESC, title`): it removed the sort but only saved
  about 3 ms, and every pick would have to update it, so we didn't add it.
  A test (`trending/tests/test_trending.py`, `TrendingAtScaleTests`) seeds
  1,000 users, checks the query count stays fixed, and checks both tabs load
  in under a second; it runs on Postgres in CI. Files: `trending/services.py`,
  `trending/management/commands/seed_crowd.py`,
  `trending/management/commands/time_trending.py`, `build.sh`. On staging
  (free Render and Neon tiers), timed from a browser outside Render: the
  Everyone tab took 0.70 s median, 0.87 s worst; Friends took 0.72 s median,
  0.80 s worst. The health check alone takes 0.40 s, so most of that is
  network. To see it: `/trending/` on staging.

## Testing strategy

- **Unit (no database):** CSV parsing and show grouping
  (`library/tests/test_import.py`); parsing and cleaning LLM replies, and the
  evaluation checks themselves (`recommendations/tests/`); TMDB result
  matching (`library/tests/test_details.py`).
- **Integration (Django `TestCase`, real database: Postgres in CI, SQLite
  locally):** uploads through the view, including re-upload, malformed files,
  size limits and per-user isolation; ranking (Elo updates, pair choice,
  ranked-list order, rejecting picks of other users' titles); title details
  caching, refresh, outage and back-off; search, follow, unfollow and
  profiles; trending order, friends-only counting and a 1,000-user timing
  test; recommendations end to end with the LLM mocked; A/B rules; seed
  commands (including running them twice); auth flow.
- **End to end (Playwright, `e2e/`, tagged `e2e`):** three user journeys in
  Chromium at desktop and iPhone sizes, run in CI's `e2e` job. Locally:
  `E2E=1 python manage.py test --tag e2e`.
- **Evaluation set (real model, on demand):** `eval_recommendations` scores
  the prompt against the real model. It isn't in CI on every pull request
  because it costs credit and its results vary; we run it after changing the
  prompt or model.
- **Mocked:** OpenRouter and TMDB. Service tests mock `chat_completion` and
  `tmdb.lookup`; client tests mock `urllib.request.urlopen` to check the
  request, the key handling and every failure mode. The browser tests patch
  the same functions inside the live server. Variant randomness on the A/B
  page is mocked too (`choose_variant`). Tests never call real external
  services.
- **Not tested:** visual layout beyond "no sideways scrolling on a phone",
  and the taste of the real model's picks (the evaluation set checks the
  shape and rules of its answers, not whether they're good films).
