terraform {
  required_version = ">= 1.11.0"

  required_providers {
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project = var.name_prefix
      Lab     = "3"
    }
  }
}

variable "aws_region" {
  type        = string
  default     = "eu-north-1"
  description = "AWS region with Aurora PostgreSQL Serverless v2 and Data API."
}

variable "name_prefix" {
  type        = string
  default     = "cloudlab3"
  description = "Prefix for the resources dedicated to this lab."

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{2,23}$", var.name_prefix))
    error_message = "Use 3–24 lowercase letters or digits, starting with a letter."
  }
}

variable "aurora_engine_version" {
  type        = string
  default     = "16.14"
  description = "Supported Aurora PostgreSQL version with scaling to zero."
}
