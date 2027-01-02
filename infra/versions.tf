terraform {
  required_version = ">= 1.11" # passwords that are written but never kept in the state need this

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }

  # Which bucket: terraform init -backend-config=backend.hcl. docs/deploy.md says how to make it.
  backend "s3" {
    key          = "deepcut.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags { tags = { app = "deepcut" } }
}
