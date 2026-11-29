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
  length  = 12
  special = false
  upper   = true
  numeric = true
}

output "generated_string" {
  value = random_string.example.result
}
