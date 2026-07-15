az functionapp identity assign --name "$FUNCTION_APP_NAME" --resource-group "$RESOURCE_GROUP"

# 1. Principal ID of the Function App's system-assigned identity
PRINCIPAL_ID=$(az functionapp identity show \
  --name "$FUNCTION_APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --query principalId -o tsv)

# 2. Resource ID of the Foundry / AI Services account
FOUNDRY_ID=$(az cognitiveservices account show \
  --name "<foundry-account-name>" \
  --resource-group "$RESOURCE_GROUP" \
  --query id -o tsv)

# 3. Assign the data-plane role that allows calling the model
az role assignment create \
  --assignee-object-id "$PRINCIPAL_ID" \
  --assignee-principal-type ServicePrincipal \
  --role "Cognitive Services User" \
  --scope "$FOUNDRY_ID"
