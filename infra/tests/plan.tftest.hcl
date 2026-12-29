# Checks the plan with simulated Azure resources. `terraform test` does not require an account.

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id = "00000000-0000-0000-0000-000000000001"
      object_id = "00000000-0000-0000-0000-000000000002"
    }
  }
}
mock_provider "random" {}

# These values are unknown until Azure has created the resource.
override_resource {
  target          = azurerm_container_app_environment.all
  override_during = plan
  values = {
    id             = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/deriba-test/providers/Microsoft.App/managedEnvironments/deriba-test"
    default_domain = "invented.swedencentral.azurecontainerapps.io"
  }
}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000000"
  owner_email     = "lena@example.com"
  email           = { host = "smtp.example.com", user = "deriba", from = "Deriba <deriba@example.com>" }
  email_password  = "invented"
}

run "without_images_there_are_no_apps" {
  command = plan
  assert {
    condition     = length(azurerm_container_app.programs) == 0 && length(azurerm_container_app_job.migration) == 0
    error_message = "Terraform must not create the apps before the images exist."
  }
  assert {
    condition     = azurerm_consumption_budget_resource_group.month.time_period[0].start_date == formatdate("YYYY-MM-01'T'00:00:00'Z'", plantimestamp())
    error_message = "Azure rejects budgets that start before the current month."
  }
}

run "with_images_only_the_server_is_public" {
  command = plan
  variables { image_tag = "1" }
  assert {
    condition     = keys(azurerm_container_app.programs) == ["server", "worker"]
    error_message = "The server and the worker are missing."
  }
  assert {
    condition     = length(azurerm_container_app.programs["worker"].ingress) == 0 && !azurerm_container_app.assistant[0].ingress[0].external_enabled
    error_message = "The worker and the assistant must not have a public address."
  }
  assert {
    condition     = !azurerm_postgresql_flexible_server.all.public_network_access_enabled
    error_message = "The database must stay in the private network."
  }
  assert {
    condition     = azurerm_container_app.programs["worker"].template[0].max_replicas == 1
    error_message = "Two workers would process the same jobs twice."
  }
  assert {
    # Each server has two processes. During an update, the processes of the new version open one connection
    # each before they receive requests. The old and the new worker open 7 connections each.
    condition = 2 * azurerm_container_app.programs["server"].template[0].max_replicas * (1 + one([
      for variable in azurerm_container_app.programs["server"].template[0].container[0].env : tonumber(variable.value)
      if variable.name == "DERIBA_DATABASE_CONNECTIONS"
    ])) + 2 * 7 <= 35
    error_message = "The smallest database allows 35 connections for the apps."
  }
  assert {
    condition     = output.address == "https://deriba-test-server.invented.swedencentral.azurecontainerapps.io"
    error_message = "The address of the server is wrong."
  }
}

run "an_own_domain_keeps_the_address_of_the_macs" {
  command = plan
  variables {
    image_tag = "1"
    domain    = "deriba.example.com"
  }
  assert {
    condition     = output.address == "https://deriba.example.com" && azurerm_container_app_custom_domain.own[0].name == "deriba.example.com"
    error_message = "The server must be reachable at var.domain."
  }
  assert {
    condition = { for variable in azurerm_container_app.programs["server"].template[0].container[0].env : variable.name => variable.value
      if contains(["DERIBA_PUBLIC_URL", "DERIBA_OTHER_HOSTS"], variable.name) } == {
      DERIBA_PUBLIC_URL  = "https://deriba.example.com"
      DERIBA_OTHER_HOSTS = "deriba-test-server.invented.swedencentral.azurecontainerapps.io"
    }
    error_message = "Macs that joined before the domain was set require the previous address."
  }
}

run "each_app_reads_only_its_own_secrets" {
  command = plan
  variables {
    image_tag = "1"
  }
  assert {
    condition     = join(", ", [for reader in keys(azurerm_role_assignment.secrets_of_apps) : reader if can(regex("admin|owner|reports", reader))]) == "migration admin-password, migration owner-password, migration reports-password"
    error_message = "Apps other than the migration must not read the passwords of the owner."
  }
  assert {
    condition     = join(", ", [for reader in keys(azurerm_role_assignment.secrets_of_apps) : reader if startswith(reader, "assistant")]) == "assistant assistant-secret"
    error_message = "The assistant must not read other secrets."
  }
  assert {
    condition = alltrue([for app in azurerm_container_app.programs : toset([for secret in app.secret : secret.name]) == toset([
      "secret-key", "app-password", "assistant-secret", "encryption-keys", "email-password",
    ])])
    error_message = "The server and the worker must receive exactly these secrets."
  }
}

run "the_server_and_the_worker_know_paddle" {
  command = plan
  variables {
    image_tag = "1"
    payment = {
      token  = "test_invented"
      prices = { personal = "pri_1", seat = "pri_2" }
    }
    payment_secrets = { paddle_api_key = "invented", paddle_webhook_secret = "invented", license_private_key = "invented" }
  }
  assert {
    # The server does not start if one of these is missing (server/deriba/settings.py).
    condition = alltrue([for app in azurerm_container_app.programs : length(setsubtract([
      "DERIBA_BILLING", "DERIBA_PADDLE_TOKEN", "DERIBA_PADDLE_API_KEY", "DERIBA_PADDLE_WEBHOOK_SECRET", "DERIBA_LICENSE_PRIVATE_KEY",
      "DERIBA_PADDLE_PRICE_PERSONAL", "DERIBA_PADDLE_PRICE_SEAT",
    ], [for variable in app.template[0].container[0].env : variable.name])) == 0])
    error_message = "The server and the worker require all values of Paddle."
  }
  assert {
    condition     = !anytrue([for variable in azurerm_container_app_job.migration[0].template[0].container[0].env : variable.name == "DERIBA_BILLING"])
    error_message = "The migration must not receive DERIBA_BILLING, because it does not have the secrets of Paddle."
  }
}

run "new_versions_and_passwords_start_the_migration_and_the_apps" {
  command = plan
  variables { image_tag = "2" }
  override_resource {
    target          = azurerm_key_vault_secret.passwords
    override_during = plan
    values = {
      versionless_id          = "https://invented.vault.azure.net/secrets/invented"
      version                 = "7"
      resource_versionless_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/deriba-test/providers/Microsoft.KeyVault/vaults/invented/secrets/invented"
    }
  }
  assert {
    condition     = terraform_data.migration[0].triggers_replace[0] == "2"
    error_message = "New versions require a migration before the apps start."
  }
  assert {
    condition = alltrue([for secret in azurerm_container_app_job.migration[0].secret :
      secret.key_vault_secret_id == "https://invented.vault.azure.net/secrets/invented/7"
    ])
    error_message = "Without the version, the migration can start with the old passwords."
  }
  assert {
    condition = alltrue([for app in concat(values(azurerm_container_app.programs), azurerm_container_app.assistant) :
      contains([for variable in app.template[0].container[0].env : variable.name], "DERIBA_SECRETS")
    ])
    error_message = "Azure restarts the apps after a new password only if a variable changes."
  }
}

run "a_wrong_name_is_refused" {
  command = plan
  variables { environment = "Test 1" }
  expect_failures = [var.environment]
}

run "a_domain_is_no_link" {
  command = plan
  variables { domain = "https://deriba.example.com" }
  expect_failures = [var.domain]
}

run "missing_secrets_of_paddle_are_named" {
  command = plan
  variables {
    payment = {
      token  = "test_invented"
      prices = { personal = "pri_1", seat = "pri_2" }
    }
  }
  expect_failures = [var.payment_secrets]
}
