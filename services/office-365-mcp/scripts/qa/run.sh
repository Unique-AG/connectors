#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
case "${1:-}" in list | -h | --help) exec .venv/bin/python -m scripts.qa.run "$@" ;; esac
set -a
. "$HOME/.config/dogfood/env"
if [ -f "$HOME/.config/dogfood/qa.env" ]; then . "$HOME/.config/dogfood/qa.env"; fi
set +a
: "${QA_OP_ITEM:?Set QA_OP_ITEM in ~/.config/dogfood/qa.env to the id of the 1Password item with the QA app key.}"
vault="${QA_OP_VAULT:-Employee}"
wait_seconds="${QA_OP_WAIT_SECONDS:-1800}"
waited=0
until op vault get "$vault" >/dev/null 2>&1; do
  if [ "$waited" -ge "$wait_seconds" ]; then
    echo "needs a person: 1Password stayed locked for ${wait_seconds} s. Unlock it, then run again" >&2
    exit 2
  fi
  if [ "$waited" -eq 0 ]; then
    echo "waiting for 1Password: unlock it and approve the op prompt" >&2
  fi
  sleep 15
  waited=$((waited + 15))
done
env_file="$(mktemp)"
trap 'rm -f "$env_file"' EXIT
cat >"$env_file" <<TEMPLATE
UNIQUE_API_KEY=op://$vault/$QA_OP_ITEM/credential
UNIQUE_APP_ID=op://$vault/$QA_OP_ITEM/APP_ID
UNIQUE_USER_ID=op://$vault/$QA_OP_ITEM/USER_ID
UNIQUE_COMPANY_ID=op://$vault/$QA_OP_ITEM/COMPANY_ID
TEMPLATE
op run --env-file "$env_file" -- .venv/bin/python -m scripts.qa.run "$@"
