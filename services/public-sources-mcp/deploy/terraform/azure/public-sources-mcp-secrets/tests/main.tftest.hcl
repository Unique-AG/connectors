# Plans only: the resources refuse to be destroyed, so a test that applied them could not clean up.
mock_provider "azurerm" {}

variables {
  key_vault_id           = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/common"
  key_vault_sensitive_id = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/sensitive"
}

run "puts_the_secrets_in_the_sensitive_vault" {
  command = plan

  assert {
    condition     = azurerm_key_vault_secret.client_secret.key_vault_id == var.key_vault_sensitive_id
    error_message = "The client secret must go to the sensitive key vault."
  }
  assert {
    condition     = azurerm_key_vault_secret.token_signing_key.key_vault_id == var.key_vault_sensitive_id
    error_message = "The token signing key must go to the sensitive key vault."
  }
  assert {
    condition     = random_bytes.client_secret.length == 32 && random_bytes.token_signing_key.length == 32
    error_message = "The client secret and the token signing key must be 32 random bytes each."
  }
}

run "rotates_the_secret_and_the_signing_key_together" {
  command = plan

  variables {
    rotation = 3
  }

  assert {
    condition = alltrue([
      random_bytes.client_secret.keepers.rotation == "3",
      random_bytes.token_signing_key.keepers.rotation == "3",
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
      azurerm_key_vault_secret.client_secret.key_vault_id == var.key_vault_id,
      azurerm_key_vault_secret.token_signing_key.key_vault_id == var.key_vault_id,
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
