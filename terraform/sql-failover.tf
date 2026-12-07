# Optional geo-failover for the ledger. Created only when a secondary server is supplied, and only if a
# QCB approval reference is recorded: the regulatory decision is enforced by the code itself.

resource "azurerm_mssql_failover_group" "ledger" {
  count = var.secondary_sql_server_id == "" ? 0 : 1

  name      = "fog-${var.name}-ledger"
  server_id = var.primary_sql_server_id
  databases = [var.ledger_database_id]
  tags      = var.tags

  partner_server {
    id = var.secondary_sql_server_id
  }

  read_write_endpoint_failover_policy {
    mode          = "Automatic"
    grace_minutes = 60
  }

  readonly_endpoint_failover_policy_enabled = true

  lifecycle {
    precondition {
      condition     = length(trimspace(var.qcb_cross_border_approval_reference)) > 0
      error_message = "A secondary outside Qatar needs a recorded QCB approval (qcb_cross_border_approval_reference)."
    }
  }
}
