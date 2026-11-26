variable "aws_region" {
  description = "AWS region for the API resources. CloudFront WAF queries still use us-east-1 in the application."
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Deployment environment name."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,15}$", var.environment))
    error_message = "environment must contain 2-16 lowercase letters, numbers or hyphens and start with a letter."
  }
}

variable "project_name" {
  description = "Short application name used in AWS resource names."
  type        = string
  default     = "wafblocklist"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,30}$", var.project_name))
    error_message = "project_name must contain lowercase letters, numbers or hyphens and start with a letter."
  }
}

variable "master_account_id" {
  description = "AWS Organizations management account that owns and runs the API."
  type        = string
  default     = ""

  validation {
    condition     = var.master_account_id == "" || can(regex("^[0-9]{12}$", var.master_account_id))
    error_message = "master_account_id must be empty or exactly 12 digits."
  }
}

variable "target_role_name" {
  description = "Role name deployed in each target account for read-only WAF/CloudFront queries."
  type        = string
  default     = "wafblocklist-readonly-query"
}

variable "execution_role_name" {
  description = "Role name assumed only by the approved WAF execution workflow."
  type        = string
  default     = "OrganizationAccountAccessRole"
}

variable "cors_origins" {
  description = "Comma-separated browser origins allowed by the FastAPI CORS middleware."
  type        = string
  default     = "http://localhost:3000"
}

variable "lambda_timeout_seconds" {
  description = "Maximum Lambda execution time."
  type        = number
  default     = 60

  validation {
    condition     = var.lambda_timeout_seconds >= 3 && var.lambda_timeout_seconds <= 900
    error_message = "lambda_timeout_seconds must be between 3 and 900."
  }
}

variable "lambda_memory_size" {
  description = "Lambda memory size in MB."
  type        = number
  default     = 512

  validation {
    condition     = var.lambda_memory_size >= 128 && var.lambda_memory_size <= 10240
    error_message = "lambda_memory_size must be between 128 and 10240 MB."
  }
}

variable "lambda_reserved_concurrency" {
  description = "Maximum concurrent queries to protect target accounts. Set to null to omit the limit."
  type        = number
  default     = 10
  nullable    = true

  validation {
    condition     = var.lambda_reserved_concurrency == null || (var.lambda_reserved_concurrency >= 1 && var.lambda_reserved_concurrency <= 1000)
    error_message = "lambda_reserved_concurrency must be null or between 1 and 1000."
  }
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days."
  type        = number
  default     = 30
}

variable "lambda_package_path" {
  description = "Path to the Lambda ZIP, relative to the infra directory, after running build-lambda.sh."
  type        = string
  default     = "../.build/wafblocklist-lambda.zip"
}

variable "tags" {
  description = "Additional tags for provisioned resources."
  type        = map(string)
  default     = {}
}

variable "api_gateway_vpc_endpoint_ids" {
  description = "Interface VPC endpoint IDs used to access the private REST API. Empty disables the API module for local-only plans."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for id in var.api_gateway_vpc_endpoint_ids : can(regex("^vpce-[a-f0-9]+$", id))])
    error_message = "api_gateway_vpc_endpoint_ids must contain valid vpce-* IDs."
  }
}

variable "enable_frontend_cloudfront" {
  description = "Provisiona bucket S3 privado e distribuição CloudFront para o frontend."
  type        = bool
  default     = false
}

variable "frontend_source_path" {
  description = "Diretório local do build React a ser enviado ao S3."
  type        = string
  default     = "../frontend/dist"
}

variable "require_auth" {
  description = "Exige identidade autenticada pelo perímetro corporativo antes de criar/aprovar planos."
  type        = bool
  default     = true
}

variable "execution_mode" {
  description = "Modo do executor; mantenha dry-run até a role de escrita ser revisada."
  type        = string
  default     = "dry-run"
}

variable "workflow_lambda_timeout_seconds" {
  description = "Timeout das Lambdas de workflow assíncrono."
  type        = number
  default     = 60
}
