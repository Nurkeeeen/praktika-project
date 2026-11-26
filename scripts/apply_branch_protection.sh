#!/usr/bin/env bash
# ЗС 10: включает защиту ветки main по docs/delivery/branch-protection.md.
# Запускает владелец репозитория: нужен GitHub CLI (https://cli.github.com/) и `gh auth login`.
#   bash scripts/apply_branch_protection.sh [owner/repo]
set -euo pipefail
REPO="${1:-Nurkeeeen/praktika-project}"

gh api --method PUT "repos/$REPO/branches/main/protection" \
  -H "Accept: application/vnd.github+json" --input - <<'JSON'
{
  "required_status_checks": {"strict": true, "contexts": ["lint", "test", "audit", "gitleaks", "trivy"]},
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 1,
    "dismiss_stale_reviews": true,
    "require_code_owner_reviews": false
  },
  "restrictions": null,
  "required_linear_history": true,
  "allow_force_pushes": false,
  "allow_deletions": false,
  "required_conversation_resolution": true
}
JSON

# слияние только squash, ветки удаляются после слияния
gh api --method PATCH "repos/$REPO" -f allow_squash_merge=true -f allow_merge_commit=false \
  -f allow_rebase_merge=false -f delete_branch_on_merge=true >/dev/null

echo "Защита main включена. Проверка:"
gh api "repos/$REPO/branches/main/protection" --jq '{checks: .required_status_checks.contexts, reviews: .required_pull_request_reviews.required_approving_review_count, linear: .required_linear_history.enabled}'
