#!/usr/bin/env bash
# Render build: install, collect static files, migrate, seed (seed is idempotent).
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py seed
# Staging (built from `main`) also gets 1,000 load-test users, so Trending can be
# checked at the size the acceptance criteria name (#8). Production stays real
# users only. Render sets RENDER_GIT_BRANCH during builds. Runs once: later
# builds find the users already there and skip.
if [ "${RENDER_GIT_BRANCH:-}" = "main" ]; then
  python manage.py seed_crowd --users 1000
fi
