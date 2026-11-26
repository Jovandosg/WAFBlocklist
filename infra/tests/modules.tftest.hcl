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

run "private_api_gateway" {
  command = plan

  module {
    source = "./modules/api_gateway"
  }

  variables {
    name_prefix          = "wafblocklist-dev"
    aws_region           = "us-east-1"
    vpc_endpoint_ids     = ["vpce-0123456789abcdef0"]
    log_retention_days   = 30
    lambda_function_name = "wafblocklist-dev-api"
    lambda_invoke_arn    = "arn:aws:lambda:us-east-1:588361999793:function:wafblocklist-dev-api"
    lambda_alias_name    = "live"
  }

  assert {
    condition     = contains(aws_api_gateway_rest_api.private.endpoint_configuration[0].types, "PRIVATE")
    error_message = "The API Gateway must use a private endpoint."
  }

  assert {
    condition     = strcontains(aws_api_gateway_rest_api.private.policy, "vpce-0123456789abcdef0")
    error_message = "The private API policy must be restricted to the VPC endpoint."
  }

  assert {
    condition     = aws_lambda_permission.api_gateway.principal == "apigateway.amazonaws.com"
    error_message = "The Lambda permission must be restricted to API Gateway."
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
