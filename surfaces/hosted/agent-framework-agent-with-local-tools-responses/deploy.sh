#!/usr/bin/env bash
set -euo pipefail

# Run from the repo root.
# Vendors core/ into the hosted agent's src folder (replacing any prior copy),
# then deploys the agent to Foundry via azd.

HOSTED_ROOT="surfaces/hosted/agent-framework-agent-with-local-tools-responses"
SRC_DIR="${HOSTED_ROOT}/src/agent-framework-agent-with-local-tools-responses"

# Load and export the hosted agent's environment variables so azd can resolve
# the ${VAR} references in azure.yaml (the container's environmentVariables) at
# deploy time. The container never ships a .env file -- it is excluded by
# .dockerignore/.azdignore -- so these values reach the deployed agent solely
# through azd's environmentVariables substitution. `set -a` exports every
# assignment so the child `azd` process sees them via os.Getenv.
set -a
# shellcheck source=/dev/null
source "${SRC_DIR}/.env"
set +a

# 1. Remove any prior vendored copy so nothing stale lingers
rm -rf "${SRC_DIR}/core"

# 2. Copy source-only core in (excludes caches and observability), replacing if present.
#    The Foundry hosted runtime handles telemetry, so the agent must not ship its
#    own observability module or configure its own exporter.
rsync -a --prune-empty-dirs \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='observability.py' \
  core/ "${SRC_DIR}/core/"

# 3. Strip the observability references from the vendored agent so it imports
#    and runs without the (excluded) observability module.
sed -i '/from core.observability import setup_observability/d' "${SRC_DIR}/core/agent.py"
sed -i '/setup_observability()/d' "${SRC_DIR}/core/agent.py"

# 4. Deploy the agent to Foundry (azure.yaml lives in the hosted root).
(cd "${HOSTED_ROOT}" && azd deploy)