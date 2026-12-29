# Installation in Azure

Terraform creates the server, the worker and the assistant in a private network, a database without a public address, and a key vault. `terraform test` checks the configuration without an account.

## First installation

The installation requires Terraform 1.11 or newer, the Azure CLI, Docker, an Azure subscription and a mail server. Write these values into `test.tfvars`, which Git ignores:

```hcl
subscription_id = "…"
owner_email     = "…"
email           = { host = "…", user = "…", from = "Deriba <…>" }
```

1. **Create the infrastructure. Azure charges you from this step on.** Terraform asks for the password of the mail server each time, because it does not store it.

   ```sh
   az login
   terraform init
   terraform apply -var-file=test.tfvars
   ```

   Repeat the last command after a minute if Azure responds with *Forbidden* for the vault. If an interrupted installation leads to *Instance cannot be destroyed*, run `terraform untaint azurerm_postgresql_flexible_server.all` first.

2. **Build and upload the images:**

   ```sh
   registry=$(terraform output -raw registry)
   az acr login --name "$registry"
   docker build --platform linux/amd64 --target server    -t "$registry.azurecr.io/deriba-server:1"    --push ..
   docker build --platform linux/amd64 --target assistant -t "$registry.azurecr.io/deriba-assistant:1" --push ..
   ```

3. **Start the services.** Add `image_tag = "1"` to `test.tfvars` and repeat `terraform apply -var-file=test.tfvars`. Terraform migrates the database, starts the services and displays the address of the server.

4. **Allow yourself to open `/admin/`** after you have signed in once:

   ```sh
   az containerapp exec --resource-group deriba-test --name deriba-test-server
   python manage.py staff you@example.com
   ```

## Your own domain

Set up the domain before the first customer, because Macs keep the address with which they connected. The Azure address remains available.

1. Display the values with `terraform output dns_records`.
2. Create two DNS records. For `deriba.example.com`:

   | Type | Name | Value |
   |---|---|---|
   | CNAME | `deriba` | `cname` |
   | TXT | `asuid.deriba` | `txt` |

   For a domain such as `example.com`, create an A record with the value `a` and the TXT record `asuid`. If the domain has CAA records, add `0 issue "digicert.com"`.

3. Add `domain = "deriba.example.com"` to `test.tfvars` after `dig deriba.example.com` returns the server, and repeat `terraform apply`. The certificate can take 20 minutes. Azure renews it automatically.

## Updates

Repeat steps 2 and 3 of the installation with the next number. If the migration fails, the old version continues to run, and Terraform prints a command that shows the reason. Migrations must be compatible with the previous version, because it runs until the new one is ready.

## Secrets

Terraform writes the secrets to the vault and does not store them. Its state contains the keys of the logs, so keep the file private.

To replace the passwords, increase the number in `test.tfvars` and repeat `terraform apply`:

```hcl
versions = { passwords = 2 }
```

- Keep all other numbers in this line. Terraform replaces each secret whose number is missing or different.
- People must sign in again afterwards, and the server can be unavailable for some minutes.
- Increase the number again if the migration cannot sign in as `deriba_admin`.
- `email_password` is the number for the password of the mail server.
- Do not change `encryption_keys`, because the stored API keys would become unreadable. To use a new encryption key, add it in front of the old one in the vault, separated by a comma.

## Payments

[Development and operation](../docs/RUNNING.md#payments) describes how you obtain these values:

```hcl
payment = {
  token  = "test_…"
  prices = {
    personal = "pri_…"
    seat     = "pri_…"
  }
}
```

Set the secrets before each `terraform` command. A new API key also requires the next number for `paddle_api_key` in `versions`.

```sh
export TF_VAR_payment_secrets='{ paddle_api_key = "…", paddle_webhook_secret = "…", license_private_key = "…" }'
```

## Operation

- Monitor `/health/worker` from outside of Azure. It returns 503 if the worker has been inactive for 5 minutes, and nobody receives messages about outages during this time.
- Run one worker only. Azure starts up to three servers, depending on the load.
- Azure enlarges the storage of the database automatically.
- Terraform refuses to delete the database and the encryption key. Remove `prevent_destroy` first if you want to delete everything.
- Use a storage account as the backend if several people manage the installation.
- Metabase cannot access the database in Azure, because it requires a connection to the private network.
