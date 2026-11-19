locals {
  name_prefix = "${var.project_name}-${var.environment}"
}

module "frontend" {
  count  = var.enable_frontend_cloudfront ? 1 : 0
  source = "./modules/frontend"

  name_prefix          = local.name_prefix
  frontend_source_path = var.frontend_source_path
  alb_dns_name         = var.existing_alb_dns_name
}
