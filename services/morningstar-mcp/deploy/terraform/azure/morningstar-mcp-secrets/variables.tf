variable "key_vault_id" {
  description = "The ID of the key vault. The encryption key goes here when key_vault_sensitive_id is null."
  type        = string
}

variable "key_vault_sensitive_id" {
  description = "The ID of the sensitive key vault for generated secrets. If set, takes precedence over key_vault_id. Pass null to use key_vault_id."
  type        = string
}

variable "encryption_key_name" {
  description = "Key Vault secret name of the Fernet key that encrypts stored sign-ins (MCP_AUTH_ENCRYPTION_KEY)."
  type        = string
  default     = "morningstar-mcp-encryption-key"
}
