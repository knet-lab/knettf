terraform {
  required_version = ">= 1.5.0"

  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

resource "random_string" "example" {
  length  = var.string_length
  special = false
  upper   = true
  numeric = true
}

locals {
  project_prefix = "tf-lab"
  label = "${local.project_prefix}-${random_string.example.result}"
}

output "generated_string" {
    value = local.label
}
