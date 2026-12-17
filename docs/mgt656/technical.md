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
  a timeout; titles then show their name only. Names in any script match
  their TMDB entry ("오징어 게임", #42). A title's page opens only for a title
  in your own history or in someone's top 10, which profiles and Trending
  already show; any other id is a 404, so nobody can list everyone's imports
  or spend TMDB calls on them (#44). Files: `library/importers.py`,
  `library/tmdb.py`, `library/details.py`, `library/tests/test_import.py`,
  `library/tests/test_details.py`. To see it: log in, upload the sample file
  linked on the Netflix page, then open `/rank/` or any title in My ranking
  (needs `TMDB_API_KEY`). Pull requests:
  [#17](https://github.com/R-G-8/sparkling-shape-repo/pull/17) (Netflix
  import) and [#24](https://github.com/R-G-8/sparkling-shape-repo/pull/24)
  (TMDB details).
- **Structured LLM output that drives app behaviour, with evaluation sets:**
  two features ask OpenRouter for JSON that follows a schema, from the server
  only, and the server checks the answer before saving it.
  - *Recommendations* (`RESPONSE_SCHEMA` in `recommendations/services.py`):
    the server drops titles already in the user's history (accents,
    punctuation, titles in any script, and other seasons of a watched show
    included), drops duplicates, cuts reasons to one line, and needs at least
    five usable items.
  - *Watch personality* (#9, `recommendations/personality.py`): a nickname
    and two or three sentences about the user's taste, written from their top
    titles. The server strips Markdown the page would show literally, keeps
    asterisks inside a title ("Don't F\*\*k with Cats"), and trims an
    over-long description to whole sentences. It is saved in
    `WatchPersonality` and shown on the user's profile, which anyone signed
    in can see (#43),
    so viewing a profile never calls the LLM; only the owner can ask for a
    new one.
  - Both share a per-user daily limit (`RECOMMENDATIONS_DAILY_LIMIT`). Every
    call counts, failed ones included (`RecommendationAttempt`, with a
    `feature` field), and every failure shows a friendly message. The API
    key stays on the server.
  - The evaluation sets (`recommendations/evals/`) send eight made-up tastes
    through each production prompt and score the raw reply with
    deterministic checks; a run fails below an 80% pass rate.
    *Recommendations*, seven checks: the first run with the course key passed
    6/8 (75%), because reasons named genres instead of the user's titles.
    After the prompt asked for a title by name, it passed 14/16 (88%, each
    case twice). *Personality*, seven checks (nickname shape, fits on the
    page uncut, two or three sentences, names two favourites, plain text,
    speaks to "you", no AI talk): the first run passed 9/16 (56%). Titles
    came back in `*italics*`, which also showed on staging, and 3 of 16
    descriptions ran past the 500 characters the page shows. After the prompt
    asked for plain text, 60 words at most and titles exactly as listed, it
    passed 16/16 (100%). The same change let the check accept a title's
    short name ("Demon Slayer"), so part of that gain is the check's. All
    runs on `anthropic/claude-haiku-4.5`. These runs used a looser check for
    naming a favourite, which also counted part of a word ("romance" for
    *Roma*) or a common word ("office comedy" for *The Office*). Since #41,
    both suites need the whole title with its own capitals. On 16 December
    we re-ran both with the stricter check, each case twice:
    recommendations passed 14/16 (88%,
    [run](https://github.com/R-G-8/sparkling-shape-repo/actions/runs/49942495478)),
    both misses a duplicated title; personality passed 16/16 (100%,
    [run](https://github.com/R-G-8/sparkling-shape-repo/actions/runs/49942506880)).
    No run failed the stricter favourite check, so the tighter rule didn't
    lower either pass rate.
  - Files: `recommendations/openrouter.py`, `recommendations/services.py`,
    `recommendations/personality.py`, `recommendations/evals/`,
    `recommendations/tests/`. To see it: `/recommendations/`, and "Write my
    watch personality" on your own profile (`/people/<you>/`), with
    `OPENROUTER_API_KEY` set; `python manage.py eval_recommendations
    [--suite personality]`, or **Actions → Recommendation evals**.
  - Pull requests:
    [#17](https://github.com/R-G-8/sparkling-shape-repo/pull/17)
    (recommendations, schema and daily limit),
    [#23](https://github.com/R-G-8/sparkling-shape-repo/pull/23) (other
    seasons of a watched show),
    [#24](https://github.com/R-G-8/sparkling-shape-repo/pull/24)
    (recommendations evaluation set, accented titles),
    [#26](https://github.com/R-G-8/sparkling-shape-repo/pull/26) (prompt fix
    after the first real run),
    [#30](https://github.com/R-G-8/sparkling-shape-repo/pull/30) (failed calls
    count toward the limit; titles in any script),
    [#32](https://github.com/R-G-8/sparkling-shape-repo/pull/32) (watch
    personality) and
    [#34](https://github.com/R-G-8/sparkling-shape-repo/pull/34) (personality
    evaluation set and prompt fix).
- **CI with end-to-end browser tests:** `.github/workflows/ci.yml` runs three
  jobs on every pull request and every push to `main`: `lint` (ruff, rules in
  `ruff.toml`), `test` (`manage.py check`, missing migrations, the unit and
  integration tests on Postgres) and `e2e` (Playwright in Chromium against
  Django's live server and Postgres). The browser tests (`e2e/test_browser.py`)
  sign up, import the sample file, rank by click, arrow key and swipe, open a
  title, get recommendations, write a watch personality, follow a friend on a
  phone-sized screen and see them on Trending, and check the A/B page counts
  one impression and one click. They fail on any
  JavaScript error. All three jobs are required checks on `main` (branch
  protection), so a pull request can't merge until they pass. To see it: the
  three checks at the bottom of any pull request, or **Actions → CI**. Pull
  requests: [#11](https://github.com/R-G-8/sparkling-shape-repo/pull/11) (first CI
  workflow), [#24](https://github.com/R-G-8/sparkling-shape-repo/pull/24)
  (`lint` and `e2e` jobs) and
  [#27](https://github.com/R-G-8/sparkling-shape-repo/pull/27) (required
  checks).
- **CD with a deliberate promote step:** merging to `main` deploys staging
  automatically. Production deploys the `production` branch, which moves only
  when someone runs **Actions → Promote to production**
  (`.github/workflows/promote.yml`). The workflow only promotes a commit on
  `main` whose CI passed. It only fast-forwards, so production never runs a
  commit that isn't on `main`. Setup is in the README. To see it: every
  promotion is listed under **Actions → Promote to production**, and the
  `production` branch's history is always part of `main`'s. Pull requests:
  [#17](https://github.com/R-G-8/sparkling-shape-repo/pull/17) (promote
  workflow and the production service) and
  [#18](https://github.com/R-G-8/sparkling-shape-repo/pull/18) (production
  database).
- **Health check:** `/healthz` returns `{"status": "ok"}` when the app and
  database respond, otherwise 503. Render uses it as the health check for both
  services. Files: `core/views.py`, `render.yaml`. To see it:
  `https://numbawatchd.onrender.com/healthz`. Pull request:
  [#11](https://github.com/R-G-8/sparkling-shape-repo/pull/11).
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
  in under a second; it runs on Postgres in CI. The query count is checked
  exactly. After seeding, the test runs `ANALYZE` on the users, rankings and
  follows tables. On 9 December two CI runs timed the Everyone query at
  1.22 s and 1.93 s, against about 10 ms locally. Test data is never
  committed, so autovacuum can't refresh the planner's statistics. If it
  last analyzed those tables while they were empty, the planner joins every
  ranking to every user (about 11 million comparisons). Faking those
  statistics locally reproduced 1.11 s, and `ANALYZE` brought it back to
  9 ms. Real databases commit their rows, so autovacuum keeps their
  statistics current. The time is the median of five runs after a warm-up.
  Files: `trending/services.py`,
  `trending/management/commands/seed_crowd.py`,
  `trending/management/commands/time_trending.py`, `build.sh`. On staging
  (free Render and Neon tiers), timed from a browser outside Render: the
  Everyone tab took 0.70 s median, 0.87 s worst; Friends took 0.72 s median,
  0.80 s worst. The health check alone takes 0.40 s, so most of that is
  network. To see it: `/trending/` on staging. Pull requests:
  [#31](https://github.com/R-G-8/sparkling-shape-repo/pull/31) (Trending,
  `seed_crowd` and the scale test),
  [#33](https://github.com/R-G-8/sparkling-shape-repo/pull/33) (staging
  timings), [#34](https://github.com/R-G-8/sparkling-shape-repo/pull/34)
  (steadier timing test) and
  [#35](https://github.com/R-G-8/sparkling-shape-repo/pull/35) (`ANALYZE`
  fix for the CI timing failure).

## Testing strategy

- **Unit (no database):** CSV parsing and show grouping
  (`library/tests/test_import.py`); parsing and cleaning LLM replies for both
  features, including Markdown and over-long text, and the evaluation checks
  themselves (`recommendations/tests/`); TMDB result matching
  (`library/tests/test_details.py`).
- **Integration (Django `TestCase`, real database: Postgres in CI, SQLite
  locally):** uploads through the view, including re-upload, malformed files,
  size limits and per-user isolation; ranking (Elo updates, pair choice,
  ranked-list order, rejecting picks of other users' titles); title details
  caching, refresh, outage and back-off; search, follow, unfollow and
  profiles; trending order, friends-only counting and a 1,000-user timing
  test; recommendations and the watch personality end to end with the LLM
  mocked (saved once and read from the database after, only the owner can
  rewrite it, the shared daily limit, every failure); A/B rules; seed commands
  (including running them twice); auth flow.
- **End to end (Playwright, `e2e/`, tagged `e2e`):** three user journeys in
  Chromium at desktop and iPhone sizes, run in CI's `e2e` job. Locally:
  `E2E=1 python manage.py test --tag e2e`.
- **Evaluation sets (real model, on demand):** `eval_recommendations` scores
  the recommendation prompt, and `--suite personality` the watch-personality
  prompt, against the real model. They aren't in CI on every pull request
  because they cost credit and their results vary; we run them after changing
  a prompt or the model, and record the pass rate in the pull request.
- **Mocked:** OpenRouter and TMDB. Service tests mock `chat_completion` and
  `tmdb.lookup`; client tests mock `urllib.request.urlopen` to check the
  request, the key handling and every failure mode. The browser tests patch
  the same functions inside the live server. Variant randomness on the A/B
  page is mocked too (`choose_variant`). Tests never call real external
  services.
- **Timing:** the 1,000-user test checks query counts exactly and time as a
  median of several runs, so a slow moment on a shared CI runner can't fail
  it but a slow page still does. It runs `ANALYZE` after seeding, so the
  planner sees the test's 1,000 users as it would see committed data.
- **Not tested:** visual layout beyond "no sideways scrolling on a phone",
  and the taste of the real model's answers (the evaluation sets check the
  shape and rules of its answers, not whether the films are good or the
  personality is funny).
