# Unit tests for the IaC github_repository module.
# Run from the test/module/ directory:
#   tofu init && tofu test
#
# Uses a mock provider so no real GitHub API calls are made.

mock_provider "github" {}

# ---------------------------------------------------------------------------
# Test: minimal configuration (only required input)
# ---------------------------------------------------------------------------
run "minimal_repository" {
  command = plan

  variables {
    name = "test-repo-minimal"
  }

  assert {
    condition     = module.under_test.name == "test-repo-minimal"
    error_message = "Repository name must match the input variable."
  }
}

# ---------------------------------------------------------------------------
# Test: public repository with ruleset
# ---------------------------------------------------------------------------
run "full_repository" {
  command = plan

  variables {
    name        = "test-repo-full"
    description = "A fully configured test repository."
    visibility  = "public"
    topics      = ["terraform", "test"]
    rulesets = [{
      name        = "main"
      target      = "branch"
      enforcement = "active"
      conditions = {
        ref_name = {
          include = ["~DEFAULT_BRANCH"]
          exclude = []
        }
      }
      rules = {
        required_signatures = true
        pull_request = {
          required_approving_review_count   = 1
          dismiss_stale_reviews_on_push     = true
          require_code_owner_review         = false
          require_last_push_approval        = false
          required_review_thread_resolution = false
          allowed_merge_methods             = ["merge", "squash", "rebase"]
        }
      }
    }]
  }

  assert {
    condition     = module.under_test.name == "test-repo-full"
    error_message = "Repository name must be 'test-repo-full'."
  }
}

# ---------------------------------------------------------------------------
# Test: archived repository
# ---------------------------------------------------------------------------
run "archived_repository" {
  command = plan

  module {
    source = "../../src/modules/github_repository"
  }

  variables {
    name     = "test-repo-archived"
    archived = true
    rulesets = [{
      name  = "main"
      rules = {}
    }]
  }

  assert {
    condition     = github_repository.this.archived
    error_message = "The repository must remain archived."
  }

  assert {
    condition     = length(github_repository_vulnerability_alerts.this) == 0 && length(github_repository_ruleset.this) == 0
    error_message = "Archived repositories must not manage vulnerability alerts or rulesets."
  }
}

run "active_repository_resources" {
  command = plan

  module {
    source = "../../src/modules/github_repository"
  }

  variables {
    name = "test-repo-active"
    rulesets = [{
      name  = "main"
      rules = {}
    }]
  }

  assert {
    condition     = length(github_repository_vulnerability_alerts.this) == 1 && length(github_repository_ruleset.this) == 1
    error_message = "Active repositories must continue to manage vulnerability alerts and rulesets."
  }
}
