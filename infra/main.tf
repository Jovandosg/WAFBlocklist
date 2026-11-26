locals {
  name_prefix = "${var.project_name}-${var.environment}"
}

module "frontend" {
  count  = var.enable_frontend_cloudfront ? 1 : 0
  source = "./modules/frontend"

  name_prefix          = local.name_prefix
  frontend_source_path = var.frontend_source_path
}

module "api_gateway" {
  count  = length(var.api_gateway_vpc_endpoint_ids) > 0 ? 1 : 0
  source = "./modules/api_gateway"

  name_prefix         = local.name_prefix
  aws_region          = var.aws_region
  vpc_endpoint_ids    = var.api_gateway_vpc_endpoint_ids
  log_retention_days  = var.log_retention_days
  lambda_function_name = module.lambda.function_name
  lambda_invoke_arn    = module.lambda.invoke_arn
  lambda_alias_name    = module.lambda.alias_name
}
