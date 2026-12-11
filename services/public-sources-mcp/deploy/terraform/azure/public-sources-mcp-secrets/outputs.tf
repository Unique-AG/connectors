output "sensitive_secrets" {
  description = "List of sensitive (generated) secrets with name and resource ID."
  value = [
    {
      name = azurerm_key_vault_secret.client_secret.name
      id   = azurerm_key_vault_secret.client_secret.id
    },
    {
      name = azurerm_key_vault_secret.token_signing_key.name
      id   = azurerm_key_vault_secret.token_signing_key.id
    },
  ]
}
