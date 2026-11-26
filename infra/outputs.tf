output "app_url" {
  description = "Public address of the application (the load balancer)"
  value       = "${local.https ? "https" : "http"}://${aws_lb.app.dns_name}"
}
output "ecr_repository" {
  description = "Set as GitHub variable ECR_REPOSITORY"
  value       = aws_ecr_repository.app.name
}
output "ecr_url" {
  description = "Push the first image here"
  value       = aws_ecr_repository.app.repository_url
}
output "asg_name" {
  description = "Set as GitHub variable ASG_NAME"
  value       = aws_autoscaling_group.app.name
}
output "github_role_arn" {
  description = "Set as GitHub variable AWS_ROLE_ARN"
  value       = aws_iam_role.github.arn
}
output "media_bucket" {
  value = aws_s3_bucket.media.bucket
}
output "db_endpoint" {
  value = aws_db_instance.db.address
}
