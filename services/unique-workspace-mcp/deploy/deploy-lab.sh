#!/usr/bin/env bash
# Deploys to the Unique LAB subscription as a Container App with its own small Postgres.
# LAB is for demos only: no client data and no production use.
# https://unique-ch.atlassian.net/wiki/spaces/DX/pages/1873739786/Labs
#
# The app is outside the QA cluster, so it reaches unique-api through QA's gateway with the access
# token of whoever is signed in.
#
#   ZITADEL_CLIENT_ID=... ./deploy-lab.sh
#
# Without ZITADEL_CLIENT_ID it stops once the callback address for that application is known.
# A rerun ships a new image and keeps the app's secrets.
set -euo pipefail

export AZURE_CORE_ONLY_SHOW_ERRORS=true
SUBSCRIPTION="698f3b43-ccb0-4f97-9e10-2ca89a7782cf"
NAME="unique-workspace-mcp"
RG="rg-lab-demo-001-${NAME}"
ENVIRONMENT="${NAME}-env"
IDENTITY="id-${NAME}"
ACR="uniqueworkspacemcpacr"
POSTGRES="${NAME}-lab-db"
DATABASE="unique_workspace_mcp"
DATABASE_USER="mcpadmin"
# Sweden Central, where the lab is, had no capacity for this size.
DATABASE_LOCATION="westeurope"
GATEWAY="https://gateway.qa.unique.app"
USER_SETTINGS_URL="${GATEWAY}/scope-management/graphql"
FEATURE_FLAGS_URL="${GATEWAY}/theme/graphql"
SHARED_LOGS="law-lab-demo-001-shared"

cd "$(dirname "${BASH_SOURCE[0]}")/../../.."
IMAGE="${ACR}.azurecr.io/${NAME}:$(git rev-parse --short=12 HEAD)"

if [[ -n "$(git status --porcelain -- packages "services/${NAME}")" ]]; then
  echo "Commit your changes first: the image is tagged with the commit." >&2
  exit 1
fi

az() { command az "$@" --subscription "${SUBSCRIPTION}"; }

if [[ "$(az group exists --name "${RG}")" != "true" ]]; then
  echo "${RG} does not exist. Add ${NAME} to lab/demo/001/config/environments.yaml in" >&2
  echo "Unique-AG/infrastructure." >&2
  exit 1
fi
LOCATION="$(az group show --name "${RG}" --query location --output tsv)"

if ! az containerapp env show --name "${ENVIRONMENT}" --resource-group "${RG}" >/dev/null 2>&1; then
  az containerapp env create --name "${ENVIRONMENT}" --resource-group "${RG}" \
    --location "${LOCATION}" --logs-destination log-analytics \
    --logs-workspace-id "$(az monitor log-analytics workspace show \
      --resource-group rg-lab-demo-001-shared --workspace-name "${SHARED_LOGS}" \
      --query customerId --output tsv)" \
    --logs-workspace-key "$(az monitor log-analytics workspace get-shared-keys \
      --resource-group rg-lab-demo-001-shared --workspace-name "${SHARED_LOGS}" \
      --query primarySharedKey --output tsv)" \
    --output none
fi
DOMAIN="$(az containerapp env show --name "${ENVIRONMENT}" --resource-group "${RG}" \
  --query properties.defaultDomain --output tsv)"
BASE_URL="https://${NAME}.${DOMAIN}"
echo "Callback address for the Zitadel application: ${BASE_URL}/auth/callback"
if [[ -z "${ZITADEL_CLIENT_ID:-}" ]]; then
  echo "Set ZITADEL_CLIENT_ID and run this again."
  exit 0
fi

az acr show --name "${ACR}" --resource-group "${RG}" >/dev/null 2>&1 ||
  az acr create --name "${ACR}" --resource-group "${RG}" --sku Basic --output none
az acr run --registry "${ACR}" --file "services/${NAME}/deploy/lab-build.yaml" \
  --set "tag=${IMAGE##*:}" --platform linux/amd64 --no-logs --output none .

if az containerapp show --name "${NAME}" --resource-group "${RG}" >/dev/null 2>&1; then
  az containerapp update --name "${NAME}" --resource-group "${RG}" --image "${IMAGE}" \
    --set-env-vars "ZITADEL_CLIENT_ID=${ZITADEL_CLIENT_ID}" \
    "UPSTREAM_USER_SETTINGS_URL=${USER_SETTINGS_URL}" \
    "UPSTREAM_FEATURE_FLAGS_URL=${FEATURE_FLAGS_URL}" --output none
  echo "Updated ${BASE_URL}/mcp"
  exit 0
fi

DATABASE_PASSWORD="$(openssl rand -hex 32)"
if az postgres flexible-server show --name "${POSTGRES}" --resource-group "${RG}" >/dev/null 2>&1; then
  az postgres flexible-server update --name "${POSTGRES}" --resource-group "${RG}" \
    --admin-password "${DATABASE_PASSWORD}" --output none
else
  # 0.0.0.0 admits Azure's own addresses only.
  az postgres flexible-server create --name "${POSTGRES}" --resource-group "${RG}" \
    --location "${DATABASE_LOCATION}" --tier Burstable --sku-name Standard_B1ms --storage-size 32 \
    --version 17 --admin-user "${DATABASE_USER}" --admin-password "${DATABASE_PASSWORD}" \
    --public-access 0.0.0.0 --yes --output none
fi
az postgres flexible-server db create --server-name "${POSTGRES}" --resource-group "${RG}" \
  --database-name "${DATABASE}" --output none

az identity create --name "${IDENTITY}" --resource-group "${RG}" --output none
IDENTITY_ID="$(az identity show --name "${IDENTITY}" --resource-group "${RG}" \
  --query id --output tsv)"
az role assignment create --role AcrPull --assignee-principal-type ServicePrincipal \
  --assignee-object-id "$(az identity show --name "${IDENTITY}" --resource-group "${RG}" \
    --query principalId --output tsv)" \
  --scope "$(az acr show --name "${ACR}" --resource-group "${RG}" --query id --output tsv)" \
  --output none

APP_ID="/subscriptions/${SUBSCRIPTION}/resourceGroups/${RG}/providers/Microsoft.App/containerApps/${NAME}"
ENVIRONMENT_ID="$(az containerapp env show --name "${ENVIRONMENT}" --resource-group "${RG}" \
  --query id --output tsv)"
# Sent as it is: `az containerapp create` takes the `-c` for an option of its own, and fills a
# definition file with nulls that Azure refuses. The file holds secrets, so only this user can read
# it, and it is gone once the script ends.
DEFINITION="$(mktemp -d)"
trap 'rm -rf "${DEFINITION}"' EXIT
cat >"${DEFINITION}/app.json" <<JSON
{
  "location": "${LOCATION}",
  "identity": {"type": "UserAssigned", "userAssignedIdentities": {"${IDENTITY_ID}": {}}},
  "properties": {
    "environmentId": "${ENVIRONMENT_ID}",
    "configuration": {
      "activeRevisionsMode": "Single",
      "ingress": {"external": true, "targetPort": 8000, "allowInsecure": false},
      "registries": [{"server": "${ACR}.azurecr.io", "identity": "${IDENTITY_ID}"}],
      "secrets": [
        {"name": "database-url", "value": "postgresql://${DATABASE_USER}:${DATABASE_PASSWORD}@${POSTGRES}.postgres.database.azure.com:5432/${DATABASE}?sslmode=verify-full"},
        {"name": "jwt-signing-key", "value": "$(openssl rand -hex 32)"},
        {"name": "transfer-link-secret", "value": "$(openssl rand -hex 32)"}
      ]
    },
    "template": {
      "scale": {"minReplicas": 1, "maxReplicas": 2},
      "containers": [
        {
          "name": "${NAME}",
          "image": "${IMAGE}",
          "command": ["/bin/sh", "-c", "alembic upgrade head && exec unique-workspace-mcp"],
          "resources": {"cpu": 0.5, "memory": "1Gi"},
          "env": [
            {"name": "HOST", "value": "0.0.0.0"},
            {"name": "MCP_BASE_URL", "value": "${BASE_URL}"},
            {"name": "ZITADEL_BASE_URL", "value": "https://id.qa.unique.app"},
            {"name": "ZITADEL_CLIENT_ID", "value": "${ZITADEL_CLIENT_ID}"},
            {"name": "ZITADEL_JWT_SIGNING_KEY", "secretRef": "jwt-signing-key"},
            {"name": "UPSTREAM_API_URL", "value": "${GATEWAY}/chat-gen2/public"},
            {"name": "UPSTREAM_SEND_ACCESS_TOKEN", "value": "true"},
            {"name": "UPSTREAM_USER_SETTINGS_URL", "value": "${USER_SETTINGS_URL}"},
            {"name": "UPSTREAM_FEATURE_FLAGS_URL", "value": "${FEATURE_FLAGS_URL}"},
            {"name": "UPSTREAM_APP_URL", "value": "https://next.qa.unique.app"},
            {"name": "TRANSFER_LINK_SECRET", "secretRef": "transfer-link-secret"},
            {"name": "DATABASE_URL", "secretRef": "database-url"}
          ]
        }
      ]
    }
  }
}
JSON
command az rest --method put --url "https://management.azure.com${APP_ID}?api-version=2024-03-01" \
  --body "@${DEFINITION}/app.json" --output none
az resource wait --ids "${APP_ID}" --created --interval 10 --timeout 600
echo "Deployed ${BASE_URL}/mcp"
