#!/usr/bin/env bash
set -euo pipefail

source .env

FUNC_DIR="surfaces/function"
APP_NAME="${FUNCTION_APP_NAME}"        # the Azure Function App resource name
RESOURCE_GROUP="${RESOURCE_GROUP}"      # the Azure resource group

# 1. Clean any prior copy so nothing stale lingers
rm -rf "${FUNC_DIR}/core"

# 2. Copy source-only core in (excludes caches)
rsync -a --prune-empty-dirs \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  core/ "${FUNC_DIR}/core/"

# 3. Generate requirements.txt from your uv lock (third-party deps)
uv export --no-hashes --no-dev --format requirements-txt > "${FUNC_DIR}/requirements.txt"

# 4. Push .env values to Azure as Application Settings
az functionapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$FUNCTION_APP_NAME" \
  --settings $(grep -vE '^\s*#|^\s*$' .env)

# 5. Publish from the function root, using Azure's remote build
cd "${FUNC_DIR}"
func azure functionapp publish "${APP_NAME}" --resource-group "${RESOURCE_GROUP}" --build remote