#!/usr/bin/env bash
# Evidence: DbHits for the radius search before and after the point index. Needs the relate CLI.
# Flags below follow the guide's CLI steps and are UNVERIFIED against 1.6.0 here; adjust if `relate --help` differs.
set -euo pipefail
DB="${1:?store path}"
Q="PROFILE MATCH (j:Jurisdiction {level:'county'}) WHERE point.distance(j.loc, point({latitude:30.2672, longitude:-97.7431})) < 60000 RETURN count(j)"
relate "$DB" -c "DROP INDEX jurisdiction_loc IF EXISTS" || true
echo "== before index"; relate "$DB" -c "$Q" | grep -o '"DbHits":[0-9]*' | head -3
relate "$DB" -c "CREATE POINT INDEX jurisdiction_loc IF NOT EXISTS FOR (j:Jurisdiction) ON (j.loc)"
echo "== after index";  relate "$DB" -c "$Q" | grep -o '"DbHits":[0-9]*' | head -3
