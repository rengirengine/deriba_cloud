# Terraform generates the passwords and writes them to the vault. They do not appear in its state or in plans.
# A new number in var.versions replaces them.

resource "azurerm_key_vault" "all" {
  name                       = local.unique_name
  location                   = var.location
  resource_group_name        = azurerm_resource_group.all.name
  tenant_id                  = data.azurerm_client_config.me.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  # Without the encryption keys, the webhooks and API keys of the companies would be unreadable.
  purge_protection_enabled = true
}

resource "azurerm_role_assignment" "secrets_of_terraform" {
  scope                = azurerm_key_vault.all.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.me.object_id
}

# The server and the worker cannot read the passwords of the administrator and the owner, because row-level
# security does not restrict these roles. An intruder could otherwise read the data of all companies.
locals {
  secrets = merge(
    { for name, secret in azurerm_key_vault_secret.passwords : name => secret },
    { encryption-keys = azurerm_key_vault_secret.encryption_keys, email-password = azurerm_key_vault_secret.email_password },
    { for name, secret in azurerm_key_vault_secret.payment : name => secret },
  )
  payment_secrets = toset(var.payment == null ? [] : ["paddle-api-key", "paddle-webhook-secret", "license-private-key"])
  secrets_of = {
    programs  = concat(["secret-key", "app-password", "assistant-secret", "encryption-keys", "email-password"], tolist(local.payment_secrets))
    assistant = ["assistant-secret"]
    migration = ["admin-password", "owner-password", "app-password", "reports-password"]
  }
  # The version ensures that the migration receives a new password before the apps. Without it, Azure would
  # update all of them at an arbitrary time within 30 minutes.
  addresses = { for name, secret in local.secrets : name => "${secret.versionless_id}/${secret.version}" }
  readers   = merge([for app, names in local.secrets_of : { for name in names : "${app} ${name}" => { app = app, secret = name } }]...)
}

resource "azurerm_role_assignment" "secrets_of_apps" {
  for_each             = local.readers
  scope                = local.secrets[each.value.secret].resource_versionless_id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.apps[each.value.app].principal_id
  principal_type       = "ServicePrincipal"
}

locals {
  passwords = toset(["admin-password", "owner-password", "app-password", "reports-password", "secret-key", "assistant-secret"])
}

ephemeral "random_password" "new" {
  for_each = setunion(local.passwords, ["encryption-key"])
  length   = each.key == "encryption-key" ? 32 : 48
  special  = false
}

resource "azurerm_key_vault_secret" "passwords" {
  for_each         = local.passwords
  name             = each.key
  key_vault_id     = azurerm_key_vault.all.id
  value_wo         = ephemeral.random_password.new[each.key].result
  value_wo_version = var.versions.passwords
  depends_on       = [azurerm_role_assignment.secrets_of_terraform]
}

resource "azurerm_key_vault_secret" "encryption_keys" {
  name             = "encryption-keys"
  key_vault_id     = azurerm_key_vault.all.id
  value_wo         = base64encode(ephemeral.random_password.new["encryption-key"].result)
  value_wo_version = var.versions.encryption_keys
  depends_on       = [azurerm_role_assignment.secrets_of_terraform]

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_key_vault_secret" "email_password" {
  name             = "email-password"
  key_vault_id     = azurerm_key_vault.all.id
  value_wo         = var.email_password
  value_wo_version = var.versions.email_password
  depends_on       = [azurerm_role_assignment.secrets_of_terraform]
}

resource "azurerm_key_vault_secret" "payment" {
  for_each         = local.payment_secrets
  name             = each.key
  key_vault_id     = azurerm_key_vault.all.id
  value_wo         = var.payment_secrets[replace(each.key, "-", "_")]
  value_wo_version = var.versions[replace(each.key, "-", "_")]
  depends_on       = [azurerm_role_assignment.secrets_of_terraform]
}

# Reading the password from the vault ensures that the database has the same one. Without the version, the
# first plan would fail, because it would read the password before Terraform has created it.
ephemeral "azurerm_key_vault_secret" "admin_password" {
  name         = azurerm_key_vault_secret.passwords["admin-password"].name
  version      = azurerm_key_vault_secret.passwords["admin-password"].version
  key_vault_id = azurerm_key_vault.all.id
}
