module "lambda" {
  source = "./modules/lambda"

  name_prefix                 = local.name_prefix
  environment                 = var.environment
  master_account_id           = var.master_account_id
  target_role_name            = var.target_role_name
  cors_origins                = var.cors_origins
  lambda_package_path         = var.lambda_package_path
  lambda_timeout_seconds      = var.lambda_timeout_seconds
  lambda_memory_size          = var.lambda_memory_size
  lambda_reserved_concurrency = var.lambda_reserved_concurrency
  log_retention_days          = var.log_retention_days
  audit_table_name            = aws_dynamodb_table.audit.name
}

module "alb_lambda" {
  count  = var.existing_alb_listener_arn == "" ? 0 : 1
  source = "./modules/alb_lambda"

  name_prefix            = local.name_prefix
  listener_arn           = var.existing_alb_listener_arn
  listener_rule_priority = var.alb_listener_rule_priority
  lambda_function_name   = module.lambda.function_name
  lambda_alias_arn       = module.lambda.alias_arn
  lambda_qualifier       = module.lambda.alias_name
}
