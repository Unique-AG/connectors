variable "key_vault_id" {
  description = "The ID of the key vault. The client secret and the token signing key go here when key_vault_sensitive_id is null."
  type        = string
}

variable "key_vault_sensitive_id" {
  description = "The ID of the sensitive key vault for generated secrets. If set, the client secret and the token signing key go here. Pass null to use key_vault_id."
  type        = string
}

variable "client_secret_name" {
  description = "Key Vault secret name of the OAuth client secret the caller registers (MCP_AUTH_CLIENT_SECRET)."
  type        = string
  default     = "public-sources-mcp-client-secret"
}

variable "token_signing_key_name" {
  description = "Key Vault secret name of the key that signs the server's tokens (MCP_AUTH_TOKEN_SIGNING_KEY)."
  type        = string
  default     = "public-sources-mcp-token-signing-key"
}

variable "rotation" {
  description = "Raise it to issue a new client secret and token signing key together. The caller's tokens stop working, and it has to register the new secret before it can connect again."
  type        = number
  default     = 0
  validation {
    condition     = var.rotation >= 0 && floor(var.rotation) == var.rotation
    error_message = "rotation is a whole number, 0 or more."
  }
}
