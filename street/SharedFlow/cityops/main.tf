# 운영 중인 기동 정책을 Git에 명시한다. 실제 인스턴스 생성·교체 권한은 요청하지 않는다.
terraform {
  required_version = "= 1.12.2"
}

variable "cap" {
  type    = number
  default = 40000
  validation {
    condition     = var.cap > 0 && var.cap <= 40000
    error_message = "월 예산 한도 초과"
  }
}

locals {
  policy = {
    nodes   = ["order", "six", "square", "stream", "ticket"]
    limit   = var.cap
    fx      = 1700
    storage = 116
    extra   = 3000000
    guarded = true
  }
}

output "policy" {
  value = local.policy
  precondition {
    condition     = (local.policy.storage * 96000 + local.policy.extra) * local.policy.fx <= var.cap * 1000000
    error_message = "고정비와 여유분이 설정 예산을 초과합니다."
  }
}
