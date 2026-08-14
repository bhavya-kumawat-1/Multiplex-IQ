# Azure Bot Service setup for the Function agent

Documents the infrastructure steps used to create an Azure Bot Service in front of
the Multiplex IQ Function agent (`multiplex-iq-agent` HTTP route). Uses a
**user-assigned managed identity** so no Entra app registration is required.


## Step 0 — Prerequisites

```bash
az login
az extension add --name botservice   # the 'az bot' commands live in an extension

# reuse existing values from .env
source .env                            # provides RESOURCE_GROUP, FUNCTION_APP_NAME
LOCATION="$(az group show -n "$RESOURCE_GROUP" --query location -o tsv)"
BOT_NAME="multiplex-iq-bot"
FUNC_HOST="${FUNCTION_APP_NAME}.azurewebsites.net"
```

## Step 1 — Create the bot's identity

Create a user-assigned managed identity and capture the values needed by the bot.

```bash
az identity create --resource-group "$RESOURCE_GROUP" --name "${BOT_NAME}-id"

IDENTITY_CLIENT_ID=$(az identity show -g "$RESOURCE_GROUP" -n "${BOT_NAME}-id" --query clientId -o tsv)
IDENTITY_RES_ID=$(az identity show -g "$RESOURCE_GROUP" -n "${BOT_NAME}-id" --query id -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)
```

## Step 2 — Create the Azure Bot resource

The `--endpoint` points at the `/api/messages` route (the Bot Framework adapter route
on the Function App).

```bash
az bot create \
  --resource-group "$RESOURCE_GROUP" \
  --name "$BOT_NAME" \
  --app-type UserAssignedMSI \
  --appid "$IDENTITY_CLIENT_ID" \
  --tenant-id "$TENANT_ID" \
  --msi-resource-id "$IDENTITY_RES_ID" \
  --endpoint "https://${FUNC_HOST}/api/messages"
```

## Step 3 — Assign the managed identity to the Function App

Attach the user-assigned identity to the Function App so the compute hosting
`/api/messages` can acquire the callback token used to reply to the bot channels.

```bash
az functionapp identity assign \
  -g "$RESOURCE_GROUP" -n "$FUNCTION_APP_NAME" \
  --identities "$IDENTITY_RES_ID"
```

## Step 4 — Give the Function the bot's identity settings

Push the bot identity settings to the Function App as application settings, then redeploy.

```bash
az functionapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$FUNCTION_APP_NAME" \
  --settings \
    MicrosoftAppType=UserAssignedMSI \
    MicrosoftAppId="$IDENTITY_CLIENT_ID" \
    MicrosoftAppTenantId="$TENANT_ID"

# redeploy so the running app picks up the new settings
bash surfaces/function/deploy.sh
```

