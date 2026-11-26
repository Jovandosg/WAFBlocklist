resource "aws_dynamodb_table" "audit" {
  name                        = "${local.name_prefix}-audit"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pk"
  range_key                   = "sk"
  deletion_protection_enabled = var.environment == "prod"
  point_in_time_recovery { enabled = true }
  server_side_encryption { enabled = true }
  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
  }
  ttl {
    attribute_name = "ttl_epoch"
    enabled        = true
  }
}

resource "aws_sqs_queue" "collection_dlq" {
  name                      = "${local.name_prefix}-collection-dlq"
  message_retention_seconds = 1209600
}
resource "aws_sqs_queue" "collection" {
  name                       = "${local.name_prefix}-collection"
  visibility_timeout_seconds = 180
  redrive_policy             = jsonencode({ deadLetterTargetArn = aws_sqs_queue.collection_dlq.arn, maxReceiveCount = 4 })
}

resource "aws_iam_role" "workflow" {
  name = "${local.name_prefix}-workflow-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17",
    Statement = [{ Effect = "Allow", Principal = { Service = "states.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}
resource "aws_iam_role_policy" "workflow" {
  role = aws_iam_role.workflow.id
  policy = jsonencode({
    Version   = "2012-10-17",
    Statement = [{ Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = [aws_lambda_function.workflow["collect_account"].arn, aws_lambda_function.workflow["execute_approved"].arn] }]
  })
}
resource "aws_sfn_state_machine" "waf" {
  name     = "${local.name_prefix}-waf-workflow"
  role_arn = aws_iam_role.workflow.arn
  definition = jsonencode({
    StartAt = "CollectAccounts",
    States = {
      CollectAccounts = { Type = "Map", ItemsPath = "$.accounts", Iterator = { StartAt = "Collect", States = { Collect = { Type = "Task", Resource = aws_lambda_function.workflow["collect_account"].arn, End = true } } }, Next = "AwaitApproval" },
      AwaitApproval   = { Type = "Choice", Choices = [{ Variable = "$.approved", BooleanEquals = true, Next = "ExecuteApproved" }], Default = "Rejected" },
      ExecuteApproved = { Type = "Map", ItemsPath = "$.accounts", ItemSelector = { "account_id.$" = "$$.Map.Item.Value.id", "account_ids.$" = "$.account_ids", "request.$" = "$.request", "request_id.$" = "$.request_id", "plan_id.$" = "$.plan_id", "status.$" = "$.status", "approved.$" = "$.approved", "requested_by.$" = "$.requested_by", "approved_by.$" = "$.approved_by" }, Iterator = { StartAt = "Execute", States = { Execute = { Type = "Task", Resource = aws_lambda_function.workflow["execute_approved"].arn, End = true } } }, Next = "Completed" },
      Rejected        = { Type = "Fail", Error = "ApprovalRejected" },
      Completed       = { Type = "Succeed" }
    }
  })
}

output "audit_table_name" { value = aws_dynamodb_table.audit.name }
output "collection_queue_url" { value = aws_sqs_queue.collection.url }
output "workflow_arn" { value = aws_sfn_state_machine.waf.arn }
