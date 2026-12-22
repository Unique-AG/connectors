output "sensitive_secrets" {
  description = "List of sensitive (generated) secrets with name and resource ID."
  value = [{
    name = azurerm_key_vault_secret.encryption_key.name
    id   = azurerm_key_vault_secret.encryption_key.id
  }]
}
