output "alb_listener_rule_arn" {
  description = "Regra /api/* instalada no listener ALB existente."
  value       = var.existing_alb_listener_arn == "" ? null : module.alb_lambda[0].listener_rule_arn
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
