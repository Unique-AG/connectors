output "sensitive_secrets" {
  description = "List of sensitive (generated) secrets with name and resource ID."
  value = [
    for secret in concat(
      azurerm_key_vault_secret.client_secret,
      azurerm_key_vault_secret.token_signing_key,
    ) : { name = secret.name, id = secret.id }
  ]
}
