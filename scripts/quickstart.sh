#!/usr/bin/env bash
# The README's walk-through, run as it stands: a Redis with a million keys, and what reading it
# costs a fork. Needs vx signed in, and to run on the worker (or READTAX_WORKER=user@worker).
set -euo pipefail
cd "$(dirname "$0")/.."
make

net=$(vx network create --name shop --json | jq -r .id)
boot=$(vx disk from-image docker.io/library/redis:7.2-alpine --name shop-boot --json | jq -r .id)
vx disk wait "$boot"
shop=$(vx machine create "$boot" --name shop --memory 1G --net "eth0=$net" --wait --json -- \
  redis-server --save '' --enable-debug-command local | jq -r .id)
sleep 3
vx machine exec "$shop" -- sh -c \
  'awk "BEGIN { for (n = 0; n < 1000000; n++) printf \"SET key:%012d %020d\r\n\", n, n }" | redis-cli --pipe'
sleep 20   # Redis goes on moving keys to its larger table for a while
point=$(vx machine capture "$shop" --name shop-ready --json | jq -r .id)
vx point wait "$point"

echo; echo "== What is the running machine's own memory used for?"
bin/readtax explain "$shop" --most 6

echo; echo "== What will 20,000 reads cost each fork?"
bin/readtax forecast "$point" --redis --touches 20000 --out forecast.json

echo; echo "== Hold the forecast against real reads, with a budget of 20 MiB a fork"
status=0
bin/readtax run "$point" --forecast forecast.json --budget 20MiB --json touch.json -- \
  redis-benchmark -t get -n 20000 -r 1000000 -q || status=$?
[ $status = 3 ] || { echo "expected to be over budget (3), got $status"; exit 1; }
jq -e .forecast.holds touch.json > /dev/null || { echo "the forecast did not hold"; exit 1; }

echo; echo "== The same reads by a client that asks Redis not to stamp them"
awk 'BEGIN { srand(7); print "CLIENT NO-TOUCH ON"; for (n = 0; n < 20000; n++) printf "GET key:%012d\n", rand() * 1000000 }' > quiet.txt
bin/readtax run "$point" --budget 20MiB --json quiet.json --put /tmp/quiet=quiet.txt -- sh -c 'redis-cli < /tmp/quiet'
