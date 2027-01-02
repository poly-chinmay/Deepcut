variable "domain" {
  description = "Where people open Deepcut, such as deepcut.example."
  type        = string
  validation {
    condition     = can(regex("^([a-z0-9-]+\\.)+[a-z]{2,}$", var.domain))
    error_message = "Give only the name, in small letters, without https://."
  }
}

variable "zone" {
  description = "The Route 53 zone that the domain is in, such as deepcut.example. It must exist already."
  type        = string
}

variable "email" {
  description = "Who gets alarms and warnings about cost."
  type        = string
}

variable "region" {
  description = "Where everything except the edge runs. CloudFront must offer VPC origins there."
  type        = string
  default     = "us-east-1"
}

variable "release" {
  description = "What runs: a commit, and the digests of its two images, which nobody can change afterwards. infra/release.sh sets it. Without it everything is made, but nothing runs yet."
  type        = object({ commit = string, app = string, pooler = string })
  default     = null
  validation {
    condition     = var.release == null || try(alltrue([for d in [var.release.app, var.release.pooler] : can(regex("^sha256:[0-9a-f]{64}$", d))]), false)
    error_message = "An image is named by its digest, sha256:..."
  }
}

variable "database_name" {
  description = "Which database server to use. Another name only after a backup was restored beside the old one (docs/deploy.md)."
  type        = string
  default     = "deepcut"
}

variable "highly_available" {
  description = "Survive the loss of a data center: a second database and Redis that take over, and two of everything else. Without it an outage can last until Amazon repairs it, and the bill is smaller."
  type        = bool
  default     = true
}

variable "copies" {
  description = "How many copies of the api may run."
  type        = object({ least = number, most = number })
  default     = { least = 2, most = 10 }
  validation {
    condition     = 1 <= var.copies.least && var.copies.least <= var.copies.most && var.copies.most <= 10
    error_message = "From 1 to 10. For more, first raise the connections in hosted/pgbouncer.ini."
  }
}

variable "database_class" {
  description = "The size of the database."
  type        = string
  default     = "db.t4g.small"
}

variable "collect" {
  description = "Whether the worker asks YouTube for new videos. docs/hosted.md says why this is off."
  type        = string
  default     = "off"
  validation {
    condition     = contains(["on", "off"], var.collect)
    error_message = "on or off."
  }
}

variable "library_fingerprint" {
  description = "Lets the owner's computer send the videos it collects. `python3 server/send.py https://the-domain` there says it. Not a secret."
  type        = string
  default     = ""
  validation {
    condition     = can(regex("^([0-9a-f]{64})?$", var.library_fingerprint))
    error_message = "64 hexadecimal digits, or nothing."
  }
}

variable "bot_control" {
  description = "Amazon's list of known bots at the edge. $10 a month and $1 per million requests."
  type        = bool
  default     = false
}

variable "monthly_budget" {
  description = "Dollars a month. A mail is sent at 80%, at 100%, and when the month is heading above it. Nothing is turned off by itself (docs/deploy.md)."
  type        = number
  default     = 450
}

variable "early_a_day" {
  description = "So many mails a day for people who fill in /early: each gets a code at once. The next ones are written to when there is room. 0: everyone waits to be let in"
  type        = number
  default     = 0
}

variable "sign_up" {
  description = "Who may make an account: invited (see infra/support.sh) or open"
  type        = string
  default     = "invited"
  validation {
    condition     = contains(["invited", "open"], var.sign_up)
    error_message = "invited or open."
  }
}
