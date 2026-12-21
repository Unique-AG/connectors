output "sensitive_secrets" {
  description = "List of sensitive (generated) secrets with name and resource ID."
  value = [
    for secret in azurerm_key_vault_secret.token_signing_key : { name = secret.name, id = secret.id }
  ]
}

output "client_secret_names" {
  description = "The Key Vault secret names of the client secret placeholders, by alias."
  value       = { for alias, secret in azurerm_key_vault_secret.client_secrets : alias => secret.name }
}
