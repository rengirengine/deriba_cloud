resource "azurerm_container_app_environment" "all" {
  name                       = local.name
  location                   = var.location
  resource_group_name        = azurerm_resource_group.all.name
  infrastructure_subnet_id   = azurerm_subnet.apps.id
  logs_destination           = "log-analytics"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.all.id
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
  lifecycle {
    ignore_changes = [infrastructure_resource_group_name]
  }
}

locals {
  # Azure assigns this name. It remains valid if var.domain is set.
  host         = "${local.name}-server.${azurerm_container_app_environment.all.default_domain}"
  address      = "https://${var.domain != "" ? var.domain : local.host}"
  server_image = "${azurerm_container_registry.all.login_server}/deriba-server:${var.image_tag}"

  variables = {
    DERIBA_PUBLIC_URL      = local.address
    DERIBA_DATABASE_HOST   = azurerm_postgresql_flexible_server.all.fqdn
    DERIBA_ASSISTANT_URL   = "https://${local.name}-assistant.internal.${azurerm_container_app_environment.all.default_domain}"
    DERIBA_EMAIL_HOST      = var.email.host
    DERIBA_EMAIL_PORT      = tostring(var.email.port)
    DERIBA_EMAIL_USER      = var.email.user
    DERIBA_EMAIL_FROM      = var.email.from
    DERIBA_TRUSTED_PROXIES = "1"
    # Macs keep the address with which they joined.
    DERIBA_OTHER_HOSTS = local.host
    # The smallest database allows 35 connections for the apps. Three servers with two processes each use 12,
    # and the worker uses 7. During an update, the new worker requires 7 more, and the new servers require 6.
    DERIBA_DATABASE_CONNECTIONS = "2"
  }
  # The migration does not receive these variables, because it would then require the secrets of Paddle.
  payment_variables = var.payment == null ? {} : merge(
    { DERIBA_BILLING = "on", DERIBA_PADDLE_TOKEN = var.payment.token },
    { for name, price in var.payment.prices : "DERIBA_PADDLE_PRICE_${upper(name)}" => price },
  )
  names_of_variables = {
    secret-key            = "DERIBA_SECRET_KEY"
    app-password          = "DERIBA_DATABASE_PASSWORD"
    assistant-secret      = "DERIBA_ASSISTANT_SECRET"
    encryption-keys       = "DERIBA_ENCRYPTION_KEYS"
    email-password        = "DERIBA_EMAIL_PASSWORD"
    paddle-api-key        = "DERIBA_PADDLE_API_KEY"
    paddle-webhook-secret = "DERIBA_PADDLE_WEBHOOK_SECRET"
    license-private-key   = "DERIBA_LICENSE_PRIVATE_KEY"
  }
  # Apps read their secrets at the start. Azure restarts them only if a variable changes.
  fingerprints = { for app, names in local.secrets_of : app => sha256(join(" ", [for name in names : local.addresses[name]])) }
  programs = {
    server = { command = [], cpu = 0.5, memory = "1Gi", most = 3 }
    worker = { command = ["python", "manage.py", "procrastinate", "worker"], cpu = 0.25, memory = "0.5Gi", most = 1 }
  }
}

resource "azurerm_container_app" "programs" {
  for_each                     = { for name, program in local.programs : name => program if local.has_apps }
  name                         = "${local.name}-${each.key}"
  container_app_environment_id = azurerm_container_app_environment.all.id
  resource_group_name          = azurerm_resource_group.all.name
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  depends_on                   = [azurerm_role_assignment.images, azurerm_role_assignment.secrets_of_apps, terraform_data.migration]

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps["programs"].id]
  }
  registry {
    server   = azurerm_container_registry.all.login_server
    identity = azurerm_user_assigned_identity.apps["programs"].id
  }
  dynamic "secret" {
    for_each = toset(local.secrets_of.programs)
    content {
      name                = secret.key
      key_vault_secret_id = local.addresses[secret.key]
      identity            = azurerm_user_assigned_identity.apps["programs"].id
    }
  }
  dynamic "ingress" {
    for_each = each.key == "server" ? [1] : []
    content {
      external_enabled = true
      target_port      = 8000
      traffic_weight {
        latest_revision = true
        percentage      = 100
      }
    }
  }
  template {
    min_replicas = 1
    max_replicas = each.value.most
    container {
      name    = each.key
      image   = local.server_image
      command = length(each.value.command) > 0 ? each.value.command : null
      cpu     = each.value.cpu
      memory  = each.value.memory
      dynamic "env" {
        for_each = merge(local.variables, local.payment_variables, { DERIBA_SECRETS = local.fingerprints.programs })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = toset(local.secrets_of.programs)
        content {
          name        = local.names_of_variables[env.key]
          secret_name = env.key
        }
      }
      dynamic "readiness_probe" {
        for_each = each.key == "server" ? [1] : []
        content {
          transport = "HTTP"
          port      = 8000
          path      = "/health"
          # The server rejects requests with other host names.
          header {
            name  = "Host"
            value = local.host
          }
        }
      }
    }
  }
}

resource "azurerm_container_app_custom_domain" "own" {
  count            = local.has_apps && var.domain != "" ? 1 : 0
  name             = var.domain
  container_app_id = azurerm_container_app.programs["server"].id
  lifecycle {
    # terraform_data.certificate changes these values.
    ignore_changes = [certificate_binding_type, container_app_environment_certificate_id]
  }
}

# Creates a free certificate and assigns it to the domain, which the provider for Azure does not support.
resource "terraform_data" "certificate" {
  count            = length(azurerm_container_app_custom_domain.own)
  triggers_replace = [azurerm_container_app_custom_domain.own[0].id]

  provisioner "local-exec" {
    command = <<-EOT
      az containerapp hostname bind --hostname ${var.domain} --validation-method HTTP --environment ${local.name} \
        --name ${local.name}-server --resource-group ${local.name} --subscription ${var.subscription_id}
    EOT
  }
}

resource "azurerm_container_app" "assistant" {
  count                        = local.has_apps ? 1 : 0
  name                         = "${local.name}-assistant"
  container_app_environment_id = azurerm_container_app_environment.all.id
  resource_group_name          = azurerm_resource_group.all.name
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  depends_on                   = [azurerm_role_assignment.images, azurerm_role_assignment.secrets_of_apps, terraform_data.migration]

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps["assistant"].id]
  }
  registry {
    server   = azurerm_container_registry.all.login_server
    identity = azurerm_user_assigned_identity.apps["assistant"].id
  }
  secret {
    name                = "assistant-secret"
    key_vault_secret_id = local.addresses["assistant-secret"]
    identity            = azurerm_user_assigned_identity.apps["assistant"].id
  }
  ingress {
    external_enabled = false
    target_port      = 8001
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }
  template {
    # Azure does not charge for an app without replicas. The next question takes a few seconds longer.
    min_replicas = 0
    max_replicas = 2
    container {
      name   = "assistant"
      image  = "${azurerm_container_registry.all.login_server}/deriba-assistant:${var.image_tag}"
      cpu    = 0.25
      memory = "0.5Gi"
      env {
        name        = "DERIBA_ASSISTANT_SECRET"
        secret_name = "assistant-secret"
      }
      env {
        name  = "DERIBA_SECRETS"
        value = local.fingerprints.assistant
      }
    }
  }
}

# Creates the database roles and migrates the tables.
resource "azurerm_container_app_job" "migration" {
  count                        = local.has_apps ? 1 : 0
  name                         = "${local.name}-migration"
  location                     = var.location
  container_app_environment_id = azurerm_container_app_environment.all.id
  resource_group_name          = azurerm_resource_group.all.name
  workload_profile_name        = "Consumption"
  replica_timeout_in_seconds   = 1800
  replica_retry_limit          = 0
  depends_on                   = [azurerm_role_assignment.images, azurerm_role_assignment.secrets_of_apps]

  manual_trigger_config {}
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps["migration"].id]
  }
  registry {
    server   = azurerm_container_registry.all.login_server
    identity = azurerm_user_assigned_identity.apps["migration"].id
  }
  dynamic "secret" {
    for_each = toset(local.secrets_of.migration)
    content {
      name                = secret.key
      key_vault_secret_id = local.addresses[secret.key]
      identity            = azurerm_user_assigned_identity.apps["migration"].id
    }
  }
  template {
    container {
      name    = "migration"
      image   = local.server_image
      command = ["python", "manage.py", "prepare_database"]
      cpu     = 0.5
      memory  = "1Gi"
      dynamic "env" {
        for_each = merge(local.variables, {
          DERIBA_DATABASE_ROLE  = "deriba_owner"
          DERIBA_DATABASE_ADMIN = azurerm_postgresql_flexible_server.all.administrator_login
          # The settings require these values, although the migration does not use them.
          DERIBA_SECRET_KEY       = "unused"
          DERIBA_ASSISTANT_SECRET = "unused"
          DERIBA_ENCRYPTION_KEYS  = "unused"
        })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = {
          DERIBA_DATABASE_PASSWORD         = "owner-password"
          DERIBA_DATABASE_OWNER_PASSWORD   = "owner-password"
          DERIBA_DATABASE_APP_PASSWORD     = "app-password"
          DERIBA_DATABASE_REPORTS_PASSWORD = "reports-password"
          DERIBA_DATABASE_ADMIN_PASSWORD   = "admin-password"
        }
        content {
          name        = env.key
          secret_name = env.value
        }
      }
    }
  }
}

# Runs the migration for new versions and new passwords before Terraform updates the apps. If it fails, the
# previous version of the apps continues to run.
resource "terraform_data" "migration" {
  count            = local.has_apps ? 1 : 0
  triggers_replace = [var.image_tag, local.fingerprints.migration]

  provisioner "local-exec" {
    environment = {
      JOB = "--name ${azurerm_container_app_job.migration[0].name} --resource-group ${local.name} --subscription ${var.subscription_id}"
    }
    command = <<-EOT
      set -e
      run=$(az containerapp job start $JOB --query name --output tsv)
      while sleep 10; do
        status=$(az containerapp job execution show $JOB --job-execution-name "$run" --query properties.status --output tsv)
        echo "$run: $status"
        case "$status" in
          Succeeded) exit 0 ;;
          Failed | Stopped | Degraded)
            echo "The migration did not succeed. This command shows the reason:"
            echo "az containerapp job logs show $JOB --execution $run --container migration"
            exit 1 ;;
        esac
      done
    EOT
  }
}

output "address" {
  value = local.address
}

output "dns_records" {
  description = "For an own domain (README.md)"
  value = {
    cname = local.host
    a     = azurerm_container_app_environment.all.static_ip_address
    txt   = azurerm_container_app_environment.all.custom_domain_verification_id
  }
}

output "registry" {
  value = azurerm_container_registry.all.name
}
