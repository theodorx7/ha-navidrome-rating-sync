#!/bin/sh

set -e
echo "Starting Navidrome/Subsonic Rating Sync App..."
export PYTHONPATH="/app/"
exec python3 -u -m opensonic_rating_sync
