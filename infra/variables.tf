variable "subscription_id" {
  description = "The ID of the Azure subscription"
  type        = string
}

variable "environment" {
  description = "The name of the environment, which is part of all resource names"
  type        = string
  default     = "test"
  validation {
    condition     = can(regex("^[a-z]{2,8}$", var.environment))
    error_message = "Use 2 to 8 lowercase letters."
  }
}

variable "location" {
  type    = string
  default = "swedencentral"
}

variable "domain" {
  description = "The domain of the server, such as deriba.example.com. Create its DNS records first (README.md)"
  type        = string
  default     = ""
  validation {
    condition     = var.domain == "" || can(regex("^([a-z0-9-]+\\.)+[a-z]{2,}$", var.domain))
    error_message = "Use lowercase letters and omit https://, as in deriba.example.com."
  }
}

variable "image_tag" {
  description = "The tag of both images in the registry. If it is empty, Terraform does not create the apps"
  type        = string
  default     = ""
}

variable "database_size" {
  description = "The size of the database server. Use GP_Standard_D2ds_v5 for customers"
  type        = string
  default     = "B_Standard_B1ms"
}

variable "monthly_budget_dollars" {
  description = "Azure sends an e-mail at 80 percent of this amount but does not stop any services"
  type        = number
  default     = 60
}

variable "owner_email" {
  description = "The recipient of the messages about costs"
  type        = string
}

variable "email" {
  description = "The mail server, which is required for sign-ins"
  type        = object({ host = string, port = optional(number, 587), user = string, from = string })
}

variable "email_password" {
  description = "The password for the mail server. Terraform asks for it each time, because it does not store it. A new password also requires a new number in versions"
  type        = string
  sensitive   = true
  ephemeral   = true
  validation {
    condition     = var.email_password != ""
    error_message = "Enter the password for the mail server, which is required for sign-ins."
  }
}

variable "payment" {
  description = "The public token and the price IDs of Paddle (docs/RUNNING.md). Payments require these values"
  type = object({
    token = string
    prices = object({
      personal = string
      seat     = string
    })
  })
  default = null
}

variable "payment_secrets" {
  description = "The two secrets of Paddle and the private key for licenses"
  type        = object({ paddle_api_key = string, paddle_webhook_secret = string, license_private_key = string })
  sensitive   = true
  ephemeral   = true
  default     = null
  validation {
    condition     = var.payment == null || try(alltrue([for secret in values(var.payment_secrets) : length(secret) > 0]), false)
    error_message = "Set TF_VAR_payment_secrets before each command, because Terraform does not store these secrets."
  }
}

variable "versions" {
  description = "Terraform replaces a secret if its number changes. Keep the numbers of all other secrets"
  type = object({
    passwords             = optional(number, 1)
    email_password        = optional(number, 1)
    encryption_keys       = optional(number, 1)
    paddle_api_key        = optional(number, 1)
    paddle_webhook_secret = optional(number, 1)
    license_private_key   = optional(number, 1)
  })
  default = {}
}
