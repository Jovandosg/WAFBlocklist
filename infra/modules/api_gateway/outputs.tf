output "api_id" {
  description = "Private REST API identifier."
  value       = aws_api_gateway_rest_api.private.id
}

output "api_endpoint" {
  description = "Private REST API invoke URL; reachable only through the configured VPC endpoint."
  value       = "https://${aws_api_gateway_rest_api.private.id}.execute-api.${var.aws_region}.amazonaws.com/${aws_api_gateway_stage.private.stage_name}"
}

output "api_execution_arn" {
  description = "Execution ARN used by the Lambda invoke permission."
  value       = aws_api_gateway_rest_api.private.execution_arn
}

output "stage_name" {
  description = "Private API stage name."
  value       = aws_api_gateway_stage.private.stage_name
}
