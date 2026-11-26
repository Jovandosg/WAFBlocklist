variable "name_prefix" {
  description = "Prefix used for API Gateway resources."
  type        = string
}

variable "aws_region" {
  description = "AWS region where the private API and Lambda are deployed."
  type        = string
}

variable "vpc_endpoint_ids" {
  description = "Interface VPC endpoint IDs allowed to invoke the private REST API."
  type        = list(string)

  validation {
    condition     = length(var.vpc_endpoint_ids) > 0 && alltrue([for id in var.vpc_endpoint_ids : can(regex("^vpce-[a-f0-9]+$", id))])
    error_message = "vpc_endpoint_ids must contain at least one valid vpce-* ID."
  }
}

variable "stage_name" {
  description = "Private REST API stage name."
  type        = string
  default     = "live"
}

variable "log_retention_days" {
  description = "API Gateway access log retention."
  type        = number
}

variable "lambda_function_name" {
  description = "Lambda function invoked by API Gateway."
  type        = string
}

variable "lambda_invoke_arn" {
  description = "Lambda invocation ARN used by the REST integration."
  type        = string
}

variable "lambda_alias_name" {
  description = "Published Lambda alias recorded on the API stage."
  type        = string
  default     = "live"
}
