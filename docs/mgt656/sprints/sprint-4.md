# Sprint 4: Trending, measured at 1,000 users

## Sprint goal

Users see what their friends and everyone else rank highest, and we show
that page staying fast with 1,000 users of data, measured rather than
assumed.

## What shipped

[#31](https://github.com/R-G-8/sparkling-shape-repo/pull/31) closes
[#8](https://github.com/R-G-8/sparkling-shape-repo/issues/8).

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
- 145 automated tests, up from 126: 142 unit and integration tests and 3
  browser tests. The phone browser test now follows a friend, opens
  Trending and checks the friend's favourite is listed first.

[#9](https://github.com/R-G-8/sparkling-shape-repo/issues/9) (AI watch
personality) did not ship this sprint.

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
- Still working: import, ranking, title details, people and profiles,
  recommendations, the A/B page
  ([`/e1531ff`](https://numbawatchd-staging.onrender.com/e1531ff),
  [`/e1531ff/stats`](https://numbawatchd-staging.onrender.com/e1531ff/stats)),
  [`/healthz`](https://numbawatchd-staging.onrender.com/healthz)

Production: https://numbawatchd.onrender.com (promoted after the check on
staging).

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
Counting the queries catches that the moment it happens.

## Backlog changes for next sprint

- [#9](https://github.com/R-G-8/sparkling-shape-repo/issues/9) (AI watch
  personality) stays open in the backlog.
- Before the A/B run: check whether it has already happened before anyone
  deletes visits from production's `Visitor` table.
- Final: write `docs/mgt656/retrospective.md` and check `/e1531ff/stats`
  right after the bot run.
