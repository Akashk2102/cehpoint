#!/bin/sh
# Creates .env with random secrets, or adds the ones an older .env is missing.
# Values that are already set are never changed. Usage: sh setup.sh
set -eu
umask 077
cd "$(dirname "$0")"

random_hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
value_of() { sed -n "s/^$1=//p" .env | tail -n 1 | tr -d '\r'; }

fill() {
  [ -n "$(value_of "$1")" ] && return
  if grep -q "^$1=" .env; then
    sed "s/^$1=.*/$1=$2/" .env > .env.new
    cat .env.new > .env
    rm .env.new
  else
    printf '%s=%s\n' "$1" "$2" >> .env
  fi
  added="$added $1"
}

added=""
if [ ! -f .env ]; then
  cat .env.example > .env
  echo "Created .env."
fi
# Make sure that a line added at the end does not join the last one.
[ -z "$(tail -c 1 .env)" ] || echo >> .env

fill POSTGRES_PASSWORD "$(random_hex 16)"
fill FINGERPRINT_KEY "$(random_hex 32)"
fill ADMIN_USERNAME admin
fill ADMIN_PASSWORD "$(random_hex 10)"
fill SESSION_SECRET "$(random_hex 32)"
fill SAMPLE_AGENT_API_KEY "amk_$(random_hex 5)_$(random_hex 24)"

if [ -n "$added" ]; then echo "Set:$added"; else echo "Every secret was already set. Nothing was changed."; fi
echo
echo "Sign in to the Admin Console with:"
echo "  Username: $(value_of ADMIN_USERNAME)"
echo "  Password: $(value_of ADMIN_PASSWORD)"
echo "Both are also in the .env file."
