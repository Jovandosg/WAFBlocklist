locals {
  workflow_lambdas = {
    collection_submit = "backend.handlers.collection_submit_handler"
    plan_submit       = "backend.handlers.plan_submit_handler"
    collect_account   = "backend.handlers.collect_account_handler"
    execute_approved  = "backend.handlers.execute_approved_handler"
  }
}

resource "aws_iam_role" "workflow_lambda" {
  name               = "${local.name_prefix}-workflow-lambda-role"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }] })
}
resource "aws_iam_role_policy" "workflow_lambda" {
  role = aws_iam_role.workflow_lambda.id
  policy = jsonencode({
    Version = "2012-10-17",
    Statement = [
      { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"], Resource = "arn:aws:logs:${var.aws_region}:*:log-group:/aws/lambda/${local.name_prefix}-*:*" },
      { Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:Query", "dynamodb:UpdateItem"], Resource = aws_dynamodb_table.audit.arn },
      { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.collection.arn },
      { Effect = "Allow", Action = ["sts:AssumeRole", "sts:SetSourceIdentity"], Resource = "arn:aws:iam::*:role/${var.target_role_name}" }
    ]
  })
}
resource "aws_lambda_function" "workflow" {
  for_each         = local.workflow_lambdas
  function_name    = "${local.name_prefix}-${each.key}"
  role             = aws_iam_role.workflow_lambda.arn
  handler          = each.value
  runtime          = "python3.12"
  filename         = var.lambda_package_path
  source_code_hash = filebase64sha256(var.lambda_package_path)
  timeout          = var.workflow_lambda_timeout_seconds
  memory_size      = 512
  environment {
    variables = {
      ENVIRONMENT           = var.environment
      AUDIT_TABLE_NAME      = aws_dynamodb_table.audit.name
      EXECUTION_MODE        = var.execution_mode
      REQUIRE_AUTH          = tostring(var.require_auth)
      AWS_MASTER_ACCOUNT_ID = var.master_account_id
      AWS_ROLE_NAME         = var.target_role_name
      AWS_EXECUTION_ROLE_NAME = var.execution_role_name
      USE_MOCK_AWS          = var.master_account_id == "" ? "true" : "false"
    }
  }
}
