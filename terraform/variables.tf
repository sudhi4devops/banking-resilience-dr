variable "name" {
  description = "Name prefix"
  type        = string
  default     = "bank-prod"
}

variable "location" {
  description = "Primary region (Qatar Central has 3 availability zones and no paired region)"
  type        = string
  default     = "qatarcentral"
}

variable "resource_group_name" {
  description = "Resource group for DR resources"
  type        = string
}

variable "primary_sql_server_id" {
  description = "Azure SQL server that hosts the payments ledger"
  type        = string
}

variable "ledger_database_id" {
  description = "Payments ledger database"
  type        = string
}

variable "secondary_sql_server_id" {
  description = <<-EOT
    Optional geo-secondary SQL server. Qatar Central has no Azure region pair, so any secondary
    outside Qatar moves regulated data across the border: leave empty unless the QCB has approved it.
  EOT
  type        = string
  default     = ""
}

variable "qcb_cross_border_approval_reference" {
  description = "Reference of the QCB approval required before replicating customer data outside Qatar"
  type        = string
  default     = ""
}

variable "tags" {
  description = "Tags for every resource"
  type        = map(string)
  default = {
    environment = "prod"
    owner       = "platform-resilience"
    cost_center = "it-banking"
    managed_by  = "terraform"
  }
}
