moved {
  from = aws_cloudwatch_log_group.lambda
  to   = module.lambda.aws_cloudwatch_log_group.lambda
}

moved {
  from = aws_iam_role.lambda_execution
  to   = module.lambda.aws_iam_role.lambda_execution
}

moved {
  from = aws_iam_role_policy.lambda_execution
  to   = module.lambda.aws_iam_role_policy.lambda_execution
}

moved {
  from = aws_lambda_function.api
  to   = module.lambda.aws_lambda_function.api
}
