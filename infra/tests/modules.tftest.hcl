mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "588361999793"
    }
  }

  mock_data "aws_organizations_organization" {
    defaults = {
      id = "o-example"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }
}

run "mock_lambda" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  variables {
    name_prefix                 = "wafblocklist-dev"
    environment                 = "dev"
    master_account_id           = ""
    target_role_name            = "wafblocklist-readonly-query"
    cors_origins                = "http://localhost:3000"
    lambda_package_path         = "../backend/requirements.txt"
    lambda_timeout_seconds      = 60
    lambda_memory_size          = 512
    lambda_reserved_concurrency = 10
    log_retention_days          = 30
  }

  assert {
    condition     = aws_lambda_function.api.environment[0].variables.USE_MOCK_AWS == "true"
    error_message = "An empty management account ID must enable mock mode."
  }

  assert {
    condition     = length(data.aws_organizations_organization.current) == 0
    error_message = "Mock mode must not discover the AWS Organization."
  }

  assert {
    condition     = !contains(keys(aws_lambda_function.api.environment[0].variables), "AWS_REGION")
    error_message = "AWS_REGION is reserved and must be provided by the Lambda runtime."
  }
}

run "aws_lambda" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  variables {
    name_prefix                 = "wafblocklist-dev"
    environment                 = "dev"
    master_account_id           = "588361999793"
    target_role_name            = "wafblocklist-readonly-query"
    cors_origins                = "http://localhost:3000"
    lambda_package_path         = "../backend/requirements.txt"
    lambda_timeout_seconds      = 60
    lambda_memory_size          = 512
    lambda_reserved_concurrency = 10
    log_retention_days          = 30
  }

  assert {
    condition     = aws_lambda_function.api.environment[0].variables.USE_MOCK_AWS == "false"
    error_message = "A management account ID must enable AWS read-only mode."
  }

  assert {
    condition     = length(data.aws_organizations_organization.current) == 1
    error_message = "AWS mode must discover the AWS Organization."
  }
}

run "reject_wrong_management_account" {
  command = plan

  module {
    source = "./modules/lambda"
  }

  variables {
    name_prefix                 = "wafblocklist-dev"
    environment                 = "dev"
    master_account_id           = "111111111111"
    target_role_name            = "wafblocklist-readonly-query"
    cors_origins                = "http://localhost:3000"
    lambda_package_path         = "../backend/requirements.txt"
    lambda_timeout_seconds      = 60
    lambda_memory_size          = 512
    lambda_reserved_concurrency = 10
    log_retention_days          = 30
  }

  expect_failures = [aws_lambda_function.api]
}

run "alb_lambda_integration" {
  command = plan

  module {
    source = "./modules/alb_lambda"
  }

  variables {
    name_prefix            = "wafblocklist-dev"
    listener_arn           = "arn:aws:elasticloadbalancing:us-east-1:588361999793:listener/app/existing/abc/def"
    listener_rule_priority = 100
    lambda_function_name   = "wafblocklist-dev-api"
    lambda_alias_arn       = "arn:aws:lambda:us-east-1:588361999793:function:wafblocklist-dev-api:live"
    lambda_qualifier       = "live"
  }

  assert {
    condition     = aws_lb_target_group.api.target_type == "lambda"
    error_message = "The existing ALB must use a Lambda target group."
  }

  assert {
    condition     = contains(flatten([for condition in aws_lb_listener_rule.api.condition : [for pattern in condition.path_pattern : pattern.values]]), "/api/*")
    error_message = "The existing ALB must route /api/* to the Lambda target group."
  }

  assert {
    condition     = aws_lambda_permission.alb.source_account == "588361999793"
    error_message = "ALB Lambda permission must be restricted to the source account."
  }
}

run "root_composition" {
  command = plan

  variables {
    environment         = "dev"
    master_account_id   = "588361999793"
    lambda_package_path = "../backend/requirements.txt"
  }

  assert {
    condition     = output.lambda_function_name == "wafblocklist-dev-api"
    error_message = "The root configuration must expose the Lambda function name."
  }

  assert {
    condition     = output.cloudwatch_log_group_name == "/aws/lambda/wafblocklist-dev-api"
    error_message = "The root configuration must expose the Lambda log group name."
  }
}
