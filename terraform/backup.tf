# Backups that survive ransomware and admin error: zone-redundant, immutable, soft-delete always on.

resource "azurerm_recovery_services_vault" "dr" {
  name                          = "rsv-${var.name}-dr"
  location                      = var.location
  resource_group_name           = var.resource_group_name
  sku                           = "Standard"
  storage_mode_type             = "ZoneRedundant" # no region pair: copies spread across 3 zones in Qatar
  cross_region_restore_enabled  = false
  soft_delete_enabled           = true
  immutability                  = "Unlocked" # lock once retention is agreed with audit; locked can't be relaxed
  public_network_access_enabled = false
  tags                          = var.tags
}

resource "azurerm_backup_policy_vm" "tier0" {
  name                           = "tier0-daily"
  resource_group_name            = var.resource_group_name
  recovery_vault_name            = azurerm_recovery_services_vault.dr.name
  policy_type                    = "V2"
  timezone                       = "Arab Standard Time"
  instant_restore_retention_days = 7

  backup {
    frequency     = "Hourly"
    time          = "00:00"
    hour_interval = 4
    hour_duration = 24
  }

  retention_daily {
    count = 35
  }

  retention_monthly {
    count    = 12
    weekdays = ["Friday"]
    weeks    = ["First"]
  }

  retention_yearly {
    count    = 7
    weekdays = ["Friday"]
    weeks    = ["First"]
    months   = ["January"]
  }
}
