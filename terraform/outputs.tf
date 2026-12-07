output "recovery_vault_id" {
  description = "Recovery Services vault for tier-0 workloads"
  value       = azurerm_recovery_services_vault.dr.id
}

output "geo_failover_enabled" {
  description = "Whether cross-border geo-failover is configured"
  value       = length(azurerm_mssql_failover_group.ledger) > 0
}
