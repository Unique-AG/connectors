# Plans only: the resources refuse to be destroyed, so a test that applied them could not clean up.
mock_provider "azurerm" {}

variables {
  key_vault_id           = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/common"
  key_vault_sensitive_id = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/sensitive"
  clients                = ["client-01", "client-02"]
}

run "puts_the_signing_key_in_the_sensitive_vault_and_the_placeholders_in_the_common_one" {
  command = plan

  assert {
    condition     = azurerm_key_vault_secret.token_signing_key[0].key_vault_id == var.key_vault_sensitive_id
    error_message = "The token signing key must go to the sensitive key vault."
  }
  assert {
    condition     = alltrue([for secret in azurerm_key_vault_secret.client_secrets : secret.key_vault_id == var.key_vault_id])
    error_message = "The client secret placeholders must go to the common key vault."
  }
  assert {
    condition     = random_bytes.token_signing_key[0].length == 32
    error_message = "The token signing key must be 32 random bytes."
  }
  assert {
    condition     = length(output.sensitive_secrets) == 1 && output.sensitive_secrets[0].name == var.token_signing_key_name
    error_message = "Only the generated signing key must be listed."
  }
}

run "leaves_one_placeholder_per_client_to_be_set_by_hand" {
  command = plan

  assert {
    condition = output.client_secret_names == {
      "client-01" = "manual-referrals-mcp-client-client-01"
      "client-02" = "manual-referrals-mcp-client-client-02"
    }
    error_message = "Each client must get a manual- placeholder named for its alias."
  }
  assert {
    condition     = alltrue([for secret in azurerm_key_vault_secret.client_secrets : secret.value == "<TO BE SET MANUALLY>"])
    error_message = "A client secret must start as a placeholder."
  }
}

run "rotates_only_the_signing_key" {
  command = plan

  variables {
    rotation = 3
  }

  assert {
    condition     = random_bytes.token_signing_key[0].keepers.rotation == "3"
    error_message = "The rotation must renew the signing key."
  }
}

run "falls_back_to_the_common_vault_without_a_sensitive_one" {
  command = plan

  variables {
    key_vault_sensitive_id = null
  }

  assert {
    condition = alltrue([
      azurerm_key_vault_secret.client_secrets["client-01"].key_vault_id == var.key_vault_id,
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

run "creates_only_the_signing_key_without_clients" {
  command = plan

  variables {
    clients = []
  }

  assert {
    condition     = length(azurerm_key_vault_secret.client_secrets) == 0 && length(azurerm_key_vault_secret.token_signing_key) == 1
    error_message = "Only the signing key must be created without clients."
  }
}

run "creates_only_the_placeholders_when_the_signing_key_comes_from_elsewhere" {
  command = plan

  variables {
    create_token_signing_key = false
  }

  assert {
    condition     = length(azurerm_key_vault_secret.token_signing_key) == 0 && length(random_bytes.token_signing_key) == 0 && length(azurerm_key_vault_secret.client_secrets) == 2
    error_message = "Only the client secret placeholders must be created when create_token_signing_key is off."
  }
  assert {
    condition     = length(output.sensitive_secrets) == 0
    error_message = "No generated secret must be listed."
  }
}

run "refuses_an_alias_with_other_characters" {
  command = plan

  variables {
    clients = ["Client_01"]
  }

  expect_failures = [var.clients]
}

run "refuses_an_alias_too_long_for_a_key_vault_secret_name" {
  command = plan

  variables {
    clients = [join("", [for _ in range(100) : "a"])]
  }

  expect_failures = [var.clients]
}

run "takes_the_longest_alias_a_key_vault_secret_name_holds" {
  command = plan

  variables {
    clients = [join("", [for _ in range(99) : "a"])]
  }

  assert {
    condition     = length(azurerm_key_vault_secret.client_secrets[join("", [for _ in range(99) : "a"])].name) == 127
    error_message = "A 99-character alias makes a 127-character secret name."
  }
}

run "refuses_an_alias_twice" {
  command = plan

  variables {
    clients = ["client-01", "client-01"]
  }

  expect_failures = [var.clients]
}

run "refuses_a_signing_key_name_key_vault_treats_as_a_client_placeholder" {
  command = plan

  variables {
    token_signing_key_name = "Manual-Referrals-MCP-Client-client-01"
  }

  expect_failures = [var.token_signing_key_name]
}

run "refuses_the_alias_of_the_secret_earlier_versions_left_in_key_vault" {
  command = plan

  variables {
    clients = ["secret"]
  }

  expect_failures = [var.clients]
}
