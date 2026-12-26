#!/bin/sh
# Prepares the database before the app starts. Safe to run every time: it deletes no data.
set -e
alembic upgrade head
python -m app.db.seed --if-empty
python -m app.db.daily
python -m app.db.index_policies
