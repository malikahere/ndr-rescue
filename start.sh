#!/usr/bin/env bash
# One container: database setup, the background worker, then the web server.
set -e
python manage.py migrate --noinput
python manage.py seed_users

# The worker restarts by itself if it ever dies. A database lease stops two from running at once.
(
  sleep 5
  python manage.py register_webhook || true
  while true; do python manage.py run_worker || true; sleep 5; done
) &

# One process with threads: conversations spend their time waiting for the TMS, not computing.
exec gunicorn config.wsgi --bind "0.0.0.0:${PORT:-8000}" --workers 1 --threads 12 --timeout 120 --access-logfile - \
  --access-logformat "%(m)s %(s)s %(M)sms"  # no paths: they hold chat links and the webhook token
