# Plans only: the resources refuse to be destroyed, so a test that applied them could not clean up.
mock_provider "azurerm" {}

variables {
  key_vault_id           = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/common"
  key_vault_sensitive_id = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/sensitive"
}

run "puts_the_secrets_in_the_sensitive_vault" {
  command = plan

  assert {
    condition     = azurerm_key_vault_secret.client_secret[0].key_vault_id == var.key_vault_sensitive_id
    error_message = "The client secret must go to the sensitive key vault."
  }
  assert {
    condition     = azurerm_key_vault_secret.token_signing_key[0].key_vault_id == var.key_vault_sensitive_id
    error_message = "The token signing key must go to the sensitive key vault."
  }
  assert {
    condition     = random_bytes.client_secret[0].length == 32 && random_bytes.token_signing_key[0].length == 32
    error_message = "The client secret and the token signing key must be 32 random bytes each."
  }
  assert {
    condition     = length(output.sensitive_secrets) == 2
    error_message = "Both generated secrets must be listed."
  }
}

run "rotates_the_secret_and_the_signing_key_together" {
  command = plan

  variables {
    rotation = 3
  }

  assert {
    condition = alltrue([
      random_bytes.client_secret[0].keepers.rotation == "3",
      random_bytes.token_signing_key[0].keepers.rotation == "3",
    ])
    error_message = "One rotation must renew the client secret and the signing key."
  }
}

run "falls_back_to_the_common_vault_without_a_sensitive_one" {
  command = plan

  variables {
    key_vault_sensitive_id = null
  }

  assert {
    condition = alltrue([
      azurerm_key_vault_secret.client_secret[0].key_vault_id == var.key_vault_id,
      azurerm_key_vault_secret.token_signing_key[0].key_vault_id == var.key_vault_id,
    ])
    error_message = "Without a sensitive key vault, the secrets must go to the common one."
  }
}

run "refuses_a_negative_rotation" {
  command = plan

  variables {
    rotation = -1
  }

  expect_failures = [var.rotation]
}

run "generates_only_the_client_secret_when_the_signing_key_comes_from_elsewhere" {
  command = plan

  variables {
    create_token_signing_key = false
  }

  assert {
    condition     = length(azurerm_key_vault_secret.token_signing_key) == 0 && length(random_bytes.token_signing_key) == 0
    error_message = "The signing key must not be generated when create_token_signing_key is off."
  }
  assert {
    condition     = length(azurerm_key_vault_secret.client_secret) == 1
    error_message = "The client secret must still be generated."
  }
  assert {
    condition     = length(output.sensitive_secrets) == 1 && output.sensitive_secrets[0].name == var.client_secret_name
    error_message = "Only the generated client secret must be listed."
  }
}

run "generates_only_the_signing_key_when_the_client_secret_comes_from_elsewhere" {
  command = plan

  variables {
    create_client_secret = false
  }

  assert {
    condition     = length(azurerm_key_vault_secret.client_secret) == 0 && length(random_bytes.client_secret) == 0 && length(azurerm_key_vault_secret.token_signing_key) == 1
    error_message = "Only the signing key must be generated when create_client_secret is off."
  }
  assert {
    condition     = length(output.sensitive_secrets) == 1 && output.sensitive_secrets[0].name == var.token_signing_key_name
    error_message = "Only the generated signing key must be listed."
  }
}

run "refuses_names_key_vault_treats_as_one_secret" {
  command = plan

  variables {
    client_secret_name     = "MCP-Auth"
    token_signing_key_name = "mcp-auth"
  }

  expect_failures = [var.token_signing_key_name]
}
