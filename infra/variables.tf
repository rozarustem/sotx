variable "region" {
  description = "AWS region"
  type        = string
  default     = "eu-central-1"
}

variable "project" {
  description = "Prefix for all resource names"
  type        = string
  default     = "possystem"
}

variable "github_repo" {
  description = "GitHub repository allowed to deploy, as owner/name"
  type        = string
}

variable "instance_type" {
  type    = string
  default = "t3.micro"
}

variable "asg_min" {
  type    = number
  default = 2 # two instances in two AZs: survives the loss of one
}

variable "asg_max" {
  type    = number
  default = 4 # hard cost ceiling for auto scaling
}

variable "db_instance_class" {
  type    = string
  default = "db.t3.micro"
}

variable "ssh_cidr" {
  description = "Your public IP as x.x.x.x/32 to open SSH (22). Empty = no SSH; use SSM Session Manager."
  type        = string
  default     = ""
}

variable "certificate_arn" {
  description = "Optional ACM certificate. If set, the ALB serves HTTPS (443) and redirects HTTP to it."
  type        = string
  default     = ""
}

variable "github_oidc_provider_arn" {
  description = "ARN of an existing GitHub OIDC provider in this account (only one may exist). Empty = create it."
  type        = string
  default     = ""
}

variable "domain" {
  description = "Optional site name, e.g. sotx.example.uz. A free ACM certificate and the DNS records are created in Route 53."
  type        = string
  default     = ""
}

variable "route53_zone" {
  description = "Route 53 hosted zone that holds the domain, e.g. example.uz (used only when domain is set)."
  type        = string
  default     = ""
}
