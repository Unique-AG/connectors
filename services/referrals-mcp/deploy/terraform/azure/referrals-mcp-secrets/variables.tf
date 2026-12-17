variable "key_vault_id" {
  description = "The ID of the key vault. The client secret placeholder always goes here; the token signing key too when key_vault_sensitive_id is null."
  type        = string
}

variable "key_vault_sensitive_id" {
  description = "The ID of the sensitive key vault for generated secrets. If set, the token signing key goes here. Pass null to use key_vault_id."
  type        = string
}

variable "create_client_secret" {
  description = "Create the placeholder for the OAuth client secret (MCP_AUTH_CLIENT_SECRET), whose value is set by hand. Turn it off when the deployment provides it another way."
  type        = bool
  default     = true
}

variable "create_token_signing_key" {
  description = "Generate the token signing key (MCP_AUTH_TOKEN_SIGNING_KEY). Turn it off when the deployment provides it another way, such as an External Secrets generator."
  type        = bool
  default     = true
}

variable "client_secret_name" {
  description = "Key Vault secret name of the OAuth client secret the caller registers (MCP_AUTH_CLIENT_SECRET)."
  type        = string
  default     = "manual-referrals-mcp-client-secret"
}

variable "token_signing_key_name" {
  description = "Key Vault secret name of the key that signs the server's tokens (MCP_AUTH_TOKEN_SIGNING_KEY)."
  type        = string
  default     = "referrals-mcp-token-signing-key"
  validation {
    # Key Vault secret names are case-insensitive.
    condition     = lower(var.token_signing_key_name) != lower(var.client_secret_name)
    error_message = "token_signing_key_name and client_secret_name must name different Key Vault secrets."
  }
}

variable "rotation" {
  description = "Raise it to issue a new token signing key, which ends every token. It does not touch the client secret, which is set by hand."
  type        = number
  default     = 0
  validation {
    condition     = var.rotation >= 0 && floor(var.rotation) == var.rotation
    error_message = "rotation is a whole number, 0 or more."
  }
}
