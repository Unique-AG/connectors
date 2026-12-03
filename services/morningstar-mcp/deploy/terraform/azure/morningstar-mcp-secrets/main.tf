# ---
# @description Fernet key that encrypts each user's stored Morningstar sign-in: username, token
#   and, with MCP_AUTH_STORE_PASSWORD=true, password. A new value makes every stored sign-in
#   unreadable and signs every user out, nothing more, so an External Secrets generator can make
#   it instead (README.md). Here it is generated once, and both resources refuse to be destroyed
#   so that an apply never signs everyone out by accident. That holds only while the module is
#   called: removing the call drops the guard with it. To stop managing the key without deleting
#   it, run `terraform state rm` on this module before removing the call.
# @length 32 bytes, URL-safe base64 (44 chars), as Fernet.generate_key() makes
# @type random_bytes#base64url
# @env MCP_AUTH_ENCRYPTION_KEY
# ---
resource "random_bytes" "encryption_key" {
  length = 32
  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_key_vault_secret" "encryption_key" {
  name            = var.encryption_key_name
  value           = replace(replace(random_bytes.encryption_key.base64, "+", "-"), "/", "_")
  content_type    = "text/plain"
  key_vault_id    = coalesce(var.key_vault_sensitive_id, var.key_vault_id)
  expiration_date = "2099-12-31T23:59:59Z"
  lifecycle {
    prevent_destroy = true
  }
}
