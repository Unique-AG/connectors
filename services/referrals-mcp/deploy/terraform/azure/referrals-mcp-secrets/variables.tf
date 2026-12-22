variable "key_vault_id" {
  description = "The ID of the key vault. The client secret placeholders always go here; the token signing key too when key_vault_sensitive_id is null."
  type        = string
}

variable "key_vault_sensitive_id" {
  description = "The ID of the sensitive key vault for generated secrets. If set, the token signing key goes here. Pass null to use key_vault_id."
  type        = string
}

variable "clients" {
  description = "The aliases of the OAuth clients, such as client-01, never a company's name. Each gets a placeholder manual-referrals-mcp-client-<alias> for its secret (MCP_AUTH_CLIENT_SECRET__<ALIAS>), whose value is set by hand."
  type        = list(string)
  default     = []
  validation {
    # A Key Vault secret name has at most 127 characters, 28 of them the placeholder's prefix.
    # manual-referrals-mcp-client-secret is the single client secret of earlier versions, kept in
    # Key Vault.
    condition     = alltrue([for alias in var.clients : can(regex("^[a-z0-9-]{1,99}$", alias)) && alias != "secret"]) && length(distinct(var.clients)) == length(var.clients)
    error_message = "Client aliases have 1 to 99 lowercase letters, digits and -, each once, and none is secret."
  }
}

variable "create_token_signing_key" {
  description = "Generate the token signing key (MCP_AUTH_TOKEN_SIGNING_KEY). Turn it off when the deployment provides it another way, such as an External Secrets generator."
  type        = bool
  default     = true
}

variable "token_signing_key_name" {
  description = "Key Vault secret name of the key that signs the server's tokens (MCP_AUTH_TOKEN_SIGNING_KEY)."
  type        = string
  default     = "referrals-mcp-token-signing-key"
  validation {
    # Key Vault secret names are case-insensitive.
    condition     = !startswith(lower(var.token_signing_key_name), "manual-referrals-mcp-client-")
    error_message = "token_signing_key_name must not name a client secret's placeholder."
  }
}

variable "rotation" {
  description = "Raise it to issue a new token signing key, which ends every token. It does not touch the client secrets, which are set by hand."
  type        = number
  default     = 0
  validation {
    condition     = var.rotation >= 0 && floor(var.rotation) == var.rotation
    error_message = "rotation is a whole number, 0 or more."
  }
}
