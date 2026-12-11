# The caller's client secret and the key that signs its tokens. Raising var.rotation issues both
# again: the caller's tokens stop working, and it has to register the new secret before it can
# connect again. The client id is not a secret; the chart sets it. Destroying a Key Vault secret
# is refused.

# ---
# @description OAuth client secret of the one caller allowed in, which a person copies into the
#   caller's MCP client.
# @length 32 bytes, hex (64 chars), safe in HTTP Basic auth without encoding
# @type random_bytes#hex
# @env MCP_AUTH_CLIENT_SECRET
# ---
resource "random_bytes" "client_secret" {
  keepers = { rotation = var.rotation }
  length  = 32
}

resource "azurerm_key_vault_secret" "client_secret" {
  name            = var.client_secret_name
  value           = random_bytes.client_secret.hex
  content_type    = "text/plain"
  key_vault_id    = coalesce(var.key_vault_sensitive_id, var.key_vault_id)
  expiration_date = "2099-12-31T23:59:59Z"
  lifecycle {
    prevent_destroy = true
  }
}

# ---
# @description Signs the server's access and refresh tokens. Only the server reads it; the caller
#   never sees it. A new value ends every token, so it stays the same between rotations.
# @length 32 bytes, hex (64 chars)
# @type random_bytes#hex
# @env MCP_AUTH_TOKEN_SIGNING_KEY
# ---
resource "random_bytes" "token_signing_key" {
  keepers = { rotation = var.rotation }
  length  = 32
}

resource "azurerm_key_vault_secret" "token_signing_key" {
  name            = var.token_signing_key_name
  value           = random_bytes.token_signing_key.hex
  content_type    = "text/plain"
  key_vault_id    = coalesce(var.key_vault_sensitive_id, var.key_vault_id)
  expiration_date = "2099-12-31T23:59:59Z"
  lifecycle {
    prevent_destroy = true
  }
}
