# Sprint 4: Trending at 1,000 users, and a watch personality

## Sprint goal

Users see what their friends and everyone else rank highest, and we show
that page staying fast with 1,000 users of data, measured rather than
assumed. Each user can also get an AI-written watch personality to share
with friends, and we measure that prompt with an evaluation set.

## What shipped

[#31](https://github.com/R-G-8/sparkling-shape-repo/pull/31) closes
[#8](https://github.com/R-G-8/sparkling-shape-repo/issues/8),
[#32](https://github.com/R-G-8/sparkling-shape-repo/pull/32) closes
[#9](https://github.com/R-G-8/sparkling-shape-repo/issues/9),
[#33](https://github.com/R-G-8/sparkling-shape-repo/pull/33) adds the staging
timings, and [#34](https://github.com/R-G-8/sparkling-shape-repo/pull/34) adds
the personality evaluation set and its fixes and steadies the 1,000-user timing
test.

- **Trending among friends and everyone**
  ([#8](https://github.com/R-G-8/sparkling-shape-repo/issues/8)).
  `/trending/` ranks titles by how many people have them in their personal
  top 10, then by how high they placed. A #1 for three people beats a #10
  for three people.
  - The **Friends** tab counts only people you follow and names them on each
    title ("In the top 10 of ava, ben and 2 more"). It opens by default once
    you follow someone.
  - The **Everyone** tab counts every user.
  - Titles link to their details page, and show a poster when TMDB already
    has one cached. The page never waits on TMDB.
- **Measured performance** (our technical-challenge item for this sprint).
  - One SQL query ranks every person's titles at once with a window function.
    So the page runs a fixed 3 queries (Everyone) or 4 (Friends), whatever
    the number of users.
  - `python manage.py seed_crowd` creates 1,000 load-test users with 15–40
    ranked titles each, and `python manage.py time_trending` times both tabs.
  - On Postgres 16 with 1,006 users and 22,125 ranked titles, as a user who
    follows 1,004 people: Everyone took 13 ms and Friends 38 ms (median query
    time), and 21 ms and 47 ms for the whole page.
  - We tried an index in the query's exact sort order. It saved about 3 ms,
    and every pick would have had to update it, so we left it out.
  - A test seeds 1,000 users and fails if the query count changes or either
    tab takes a second or more. It runs on Postgres in CI. The numbers and
    query plan are in [technical.md](../technical.md).
- **Staging has 1,000 load-test users.** `build.sh` runs `seed_crowd` on
  staging builds (from `main`) only. Production has real users only.
- **AI watch personality**
  ([#9](https://github.com/R-G-8/sparkling-shape-repo/issues/9)). On your own
  profile, "Write my watch personality" sends your top titles to OpenRouter,
  from the server only, and gets back JSON: a nickname ("The Thoughtful
  Thriller Connoisseur") and two or three sentences about your taste.
  - It is saved (`WatchPersonality`) and shown on your profile, where friends
    see it. Viewing a profile never calls the LLM; only you can ask for a new
    one.
  - It shares the daily AI limit with recommendations, and every call counts,
    failed ones included. Too little history, a missing key or a failed call
    each show a friendly message.
  - Tests mock the LLM.
- **An evaluation set for the personality prompt**
  ([#34](https://github.com/R-G-8/sparkling-shape-repo/pull/34)). The same
  eight made-up tastes as the recommendation evals go through the production
  prompt, and seven checks score each raw reply. The first run with the
  course key passed 9/16 (56%). After the prompt change described below, it
  passed 16/16 (100%). Run it with `eval_recommendations --suite personality`
  or **Actions → Recommendation evals**.
- **A fixed timing test**
  ([#34](https://github.com/R-G-8/sparkling-shape-repo/pull/34),
  [#35](https://github.com/R-G-8/sparkling-shape-repo/pull/35)). Two CI runs
  on `main` timed the Everyone query at 1.22 s and 1.93 s. Both failed the
  build and blocked promotion; the same query takes about 10 ms locally. #34
  took the median of five runs, assuming a slow runner, and it failed again.
  The real cause was in the test database. The 1,000 test users are never
  committed, so Postgres's autovacuum can't see them, and its statistics
  could still say the tables were empty. The planner then compared every
  ranking with every user, about 11 million comparisons. Faking those
  statistics locally reproduced it (1.11 s), and running `ANALYZE` after
  seeding, as autovacuum does on a real database, fixed it. Staging and
  production commit their data, so they were never affected.
- 171 automated tests, up from 126: 168 unit and integration tests and 3
  browser tests. The phone browser test follows a friend, opens Trending and
  checks the friend's favourite is listed first. The new-user browser test
  now writes a watch personality.

## What works on staging now

Staging: https://numbawatchd-staging.onrender.com

- [`/trending/`](https://numbawatchd-staging.onrender.com/trending/): log in
  as the admin grader, who follows the four demo people, to see the Friends
  tab. Everyone covers the 1,000 load-test users too: its top title, Roma, is
  in the top 10 of 729 people.
- Timed on staging after the deploy, from a test account following the four
  demo people (10 requests each, measured in a browser outside Render):

  | Page | Median | Worst |
  |---|---|---|
  | `/healthz` (one database ping; the network baseline) | 0.40 s | 0.87 s |
  | `/trending/?tab=everyone` | 0.70 s | 0.87 s |
  | `/trending/?tab=friends` | 0.72 s | 0.80 s |
  | `/people/` (for comparison) | 0.54 s | 0.58 s |

  Every request stayed under a second end to end. Most of that time is the
  network and the free Render and Neon tiers: the health check alone takes
  0.40 s. The queries themselves took 13–38 ms locally.
- Watch personality, tried on staging with the course key on 9 December as a
  new account: sign up, import the sample file, 12 picks, then "Write my
  watch personality" on `/people/<you>/`. It wrote "The Thoughtful Thriller
  Connoisseur", naming Glass Onion, The Social Dilemma and Dark, and a reload
  showed the same text from the database. It also showed `*think*` with its
  asterisks, which led to the evaluation set and fixes in
  [#34](https://github.com/R-G-8/sparkling-shape-repo/pull/34).
- Still working: import, ranking, title details, people and profiles,
  recommendations, the A/B page
  ([`/e1531ff`](https://numbawatchd-staging.onrender.com/e1531ff),
  [`/e1531ff/stats`](https://numbawatchd-staging.onrender.com/e1531ff/stats)),
  [`/healthz`](https://numbawatchd-staging.onrender.com/healthz)

Production: https://numbawatchd.onrender.com. On 9 December, after these
checks on staging and with CI green, **Promote to production**
([run](https://github.com/R-G-8/sparkling-shape-repo/actions/runs/48406125532))
moved it from #30 to `main` at `9338046` (the merge of
[#35](https://github.com/R-G-8/sparkling-shape-repo/pull/35)). Render then
deployed it: `/trending/` went from 404 to the login redirect, `/healthz`
stays OK, and `/e1531ff/stats` still works with its data intact. The A/B
code is unchanged since Sprint 3, and the only migration adds the watch
personality table and a column with a default.

| Trending, Friends tab (phone) | Trending, Everyone tab (desktop, 1,000 users) |
|---|---|
| ![Friends tab](img/sprint-4-trending-friends-phone.png) | ![Everyone tab](img/sprint-4-trending-everyone.png) |

## Working with our agents

We asked Claude Code to measure before optimising. It seeded 1,000 users on a
local Postgres, timed both tabs, and read the query plan before adding any
index. The plan showed the existing per-user index already doing most of the
work. An index matching the query's sort order removed one step, but saved
only about 3 ms, so we didn't add it. Without the numbers, "add indexes"
would have gone in as a matter of course, and every pick would have paid for
an index the page didn't need.

The scale test is the part we would keep for any feature with a performance
criterion. It counts queries as well as timing them, because a timing test
can pass on a fast laptop while a loop of one query per user slips in.
Counting the queries catches that the moment it happens. The timing half
then failed on CI, at 1.22 s for a query that takes 10 ms. Our first fix,
taking the median of five runs, treated that as noise, and the test failed
again at 1.93 s. The second time we reproduced it before fixing it: stale
planner statistics, which only happen in the test database. A test that
fails "sometimes" has a cause; a retry or a wider margin only hides it until
it comes back.

The watch personality's own tests all passed, because they mock the LLM, and
a mocked reply is as tidy as whoever wrote it. The first real reply on
staging showed Markdown asterisks. So we had Claude Code build an evaluation
set for the personality prompt before touching the prompt, and the first run
put a number on it: 9/16, with Markdown in 2 runs and 3 descriptions too long
for the page. Only then did we change the prompt (16/16) and make the server
strip Markdown and trim at a sentence end, so a bad reply still looks right.
Lesson: an AI feature isn't tested until the real model has been scored.

## Backlog changes for next sprint

- [#8](https://github.com/R-G-8/sparkling-shape-repo/issues/8) and
  [#9](https://github.com/R-G-8/sparkling-shape-repo/issues/9) are done, so
  every user story in the backlog is now closed.
- A/B run: on 9 December production's `/e1531ff/stats` already showed 491
  visitors (kudos 250 impressions and 32 clicks, thanks 241 and 204). Before
  anyone deletes visits from production's `Visitor` table, check their
  timestamps in `/admin` against the announced bot window, and keep
  production unchanged through that window.
- Two Claude Code sessions built Trending at the same time this sprint, and
  one session's work was thrown away. Next time: assign the issue on the
  board before starting an agent on it.
- Final: write `docs/mgt656/retrospective.md` and check `/e1531ff/stats`
  right after the bot run.
