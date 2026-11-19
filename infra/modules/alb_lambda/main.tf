variable "name_prefix" { type = string }
variable "listener_arn" { type = string }
variable "listener_rule_priority" { type = number }
variable "lambda_function_name" { type = string }
variable "lambda_alias_arn" { type = string }
variable "lambda_qualifier" { type = string }

resource "aws_lb_target_group" "api" {
  name        = "${var.name_prefix}-lambda"
  target_type = "lambda"

  health_check {
    enabled             = true
    path                = "/api/v1/health"
    matcher             = "200"
    interval            = 35
    timeout             = 30
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lambda_permission" "alb" {
  statement_id   = "AllowExistingAlbTargetGroupInvoke"
  action         = "lambda:InvokeFunction"
  function_name  = var.lambda_function_name
  qualifier      = var.lambda_qualifier
  principal      = "elasticloadbalancing.amazonaws.com"
  source_arn     = aws_lb_target_group.api.arn
  source_account = data.aws_caller_identity.current.account_id
}

data "aws_caller_identity" "current" {}

resource "aws_lb_target_group_attachment" "api" {
  target_group_arn = aws_lb_target_group.api.arn
  target_id        = var.lambda_alias_arn
  depends_on       = [aws_lambda_permission.alb]
}

resource "aws_lb_listener_rule" "api" {
  listener_arn = var.listener_arn
  priority     = var.listener_rule_priority

  condition {
    path_pattern {
      values = ["/api/*"]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
}

output "target_group_arn" { value = aws_lb_target_group.api.arn }
output "listener_rule_arn" { value = aws_lb_listener_rule.api.arn }
