output "private_api_endpoint" {
  description = "Private REST API invoke URL, reachable through the configured VPC endpoint."
  value       = length(var.api_gateway_vpc_endpoint_ids) > 0 ? module.api_gateway[0].api_endpoint : null
}

output "private_api_id" {
  description = "Private REST API identifier."
  value       = length(var.api_gateway_vpc_endpoint_ids) > 0 ? module.api_gateway[0].api_id : null
}

output "frontend_distribution_domain_name" {
  description = "Domínio CloudFront do frontend privado."
  value       = var.enable_frontend_cloudfront ? module.frontend[0].distribution_domain_name : null
}

output "frontend_bucket_name" {
  description = "Bucket privado que recebe o build React."
  value       = var.enable_frontend_cloudfront ? module.frontend[0].bucket_name : null
}

output "lambda_function_name" {
  description = "Deployed Lambda function name."
  value       = module.lambda.function_name
}

output "lambda_execution_role_arn" {
  description = "Lambda execution role ARN."
  value       = module.lambda.execution_role_arn
}

output "cloudwatch_log_group_name" {
  description = "Lambda CloudWatch log group."
  value       = module.lambda.log_group_name
}
