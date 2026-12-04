#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a
. "$HOME/.config/dogfood/env"
if [ -f "$HOME/.config/dogfood/qa.env" ]; then . "$HOME/.config/dogfood/qa.env"; fi
set +a
: "${QA_OP_ITEM:?Set QA_OP_ITEM in ~/.config/dogfood/qa.env to the id of the 1Password item with the QA app key.}"
vault="${QA_OP_VAULT:-Employee}"
if ! op vault get "$vault" >/dev/null 2>&1; then
  echo "needs a person: unlock 1Password and approve the op prompt, then run again" >&2
  exit 2
fi
env_file="$(mktemp)"
trap 'rm -f "$env_file"' EXIT
cat >"$env_file" <<TEMPLATE
UNIQUE_API_KEY=op://$vault/$QA_OP_ITEM/credential
UNIQUE_APP_ID=op://$vault/$QA_OP_ITEM/APP_ID
UNIQUE_USER_ID=op://$vault/$QA_OP_ITEM/USER_ID
UNIQUE_COMPANY_ID=op://$vault/$QA_OP_ITEM/COMPANY_ID
TEMPLATE
op run --env-file "$env_file" -- .venv/bin/python -m scripts.qa.run "$@"
