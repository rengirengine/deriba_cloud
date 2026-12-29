# infra/README.md describes the installation.

provider "azurerm" {
  subscription_id = var.subscription_id
  # New subscriptions support only a few services until the others are registered.
  resource_providers_to_register = [
    "Microsoft.App",
    "Microsoft.ContainerRegistry",
    "Microsoft.ContainerService",
    "Microsoft.DBforPostgreSQL",
    "Microsoft.KeyVault",
    "Microsoft.ManagedIdentity",
    "Microsoft.Network",
    "Microsoft.OperationalInsights",
  ]
  features {}
}

data "azurerm_client_config" "me" {}

locals {
  name = "deriba-${var.environment}"
  # The names of registries, vaults and databases must be unique in all of Azure.
  unique_name = "deriba${var.environment}${substr(sha256(var.subscription_id), 0, 8)}"
  has_apps    = var.image_tag != ""
}

resource "azurerm_resource_group" "all" {
  name     = local.name
  location = var.location
}

resource "azurerm_consumption_budget_resource_group" "month" {
  name              = "month"
  resource_group_id = azurerm_resource_group.all.id
  amount            = var.monthly_budget_dollars
  time_grain        = "Monthly"
  time_period {
    # Azure rejects dates before the current month.
    start_date = formatdate("YYYY-MM-01'T'00:00:00'Z'", plantimestamp())
  }
  notification {
    operator       = "GreaterThan"
    threshold      = 80
    contact_emails = [var.owner_email]
  }
  lifecycle {
    # Otherwise, Terraform would replace the budget each month.
    ignore_changes = [time_period]
  }
}

# --- Network: only the server has a public address --------------------------------------

resource "azurerm_virtual_network" "all" {
  name                = local.name
  location            = var.location
  resource_group_name = azurerm_resource_group.all.name
  address_space       = ["10.20.0.0/16"]
}

resource "azurerm_subnet" "apps" {
  name                 = "apps"
  resource_group_name  = azurerm_resource_group.all.name
  virtual_network_name = azurerm_virtual_network.all.name
  address_prefixes     = ["10.20.0.0/24"]
  delegation {
    name = "apps"
    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_subnet" "database" {
  name                 = "database"
  resource_group_name  = azurerm_resource_group.all.name
  virtual_network_name = azurerm_virtual_network.all.name
  address_prefixes     = ["10.20.1.0/28"]
  delegation {
    name = "database"
    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_private_dns_zone" "database" {
  name                = "${local.name}.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.all.name
}

resource "azurerm_private_dns_zone_virtual_network_link" "database" {
  name                = "database"
  private_dns_zone_id = azurerm_private_dns_zone.database.id
  virtual_network_id  = azurerm_virtual_network.all.id
}

# --- Database ----------------------------------------------------------------------------

resource "azurerm_postgresql_flexible_server" "all" {
  name                              = local.unique_name
  location                          = var.location
  resource_group_name               = azurerm_resource_group.all.name
  version                           = "18"
  sku_name                          = var.database_size
  storage_mb                        = 32768
  auto_grow_enabled                 = true
  backup_retention_days             = 14
  delegated_subnet_id               = azurerm_subnet.database.id
  private_dns_zone_id               = azurerm_private_dns_zone.database.id
  public_network_access_enabled     = false
  administrator_login               = "deriba_admin"
  administrator_password_wo         = ephemeral.azurerm_key_vault_secret.admin_password.value
  administrator_password_wo_version = var.versions.passwords
  depends_on                        = [azurerm_private_dns_zone_virtual_network_link.database]

  lifecycle {
    # Azure selects the zone and enlarges the storage.
    ignore_changes  = [zone, storage_mb]
    prevent_destroy = true
  }
}

# --- Images and logs ---------------------------------------------------------------------

resource "azurerm_container_registry" "all" {
  name                = local.unique_name
  location            = var.location
  resource_group_name = azurerm_resource_group.all.name
  sku                 = "Basic"
}

resource "azurerm_log_analytics_workspace" "all" {
  name                = local.name
  location            = var.location
  resource_group_name = azurerm_resource_group.all.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.5
}

# The apps use these identities to load images and to read the secrets that secrets.tf assigns to them. The
# server and the worker share an identity.
resource "azurerm_user_assigned_identity" "apps" {
  for_each            = toset(["programs", "assistant", "migration"])
  name                = "${local.name}-${each.key}"
  location            = var.location
  resource_group_name = azurerm_resource_group.all.name
}

resource "azurerm_role_assignment" "images" {
  for_each             = azurerm_user_assigned_identity.apps
  scope                = azurerm_container_registry.all.id
  role_definition_name = "AcrPull"
  principal_id         = each.value.principal_id
  principal_type       = "ServicePrincipal"
}
