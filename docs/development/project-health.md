# Review project health

Start with the people using SensorFlow. Can a producer team check its own data, understand a failure and upgrade safely? A repeatable report from a real integration is more useful than a star count.

## Collect evidence of use

1. **First integration.** Run the [producer check](../tutorials/producer-ci.md) against a synthetic export from an independent project. Record the exact SensorFlow revision and the first point of friction. Keep private deployments and operator data out of public reports.
2. **Maintenance.** For a reproducible problem, link the issue, regression test, fix and upgrade note. Give a contributor a small task with a verifiable outcome from the [backlog](backlog.md). Explain review decisions and credit the author.
3. **Distribution.** Follow the [release checks](release.md) when a change warrants a release. Confirm naming, licensing and owner approval before distribution. Keep a record of actual consumers, distinct dependent packages and registry downloads with their sources and time windows. Count each measure separately.

## Reproduce the OpenSSF measurement

Once the workflow is on the default branch, choose **Actions → OpenSSF Criticality Score → Run workflow** on GitHub. The workflow also tests itself on same-repository pull requests that change its definition. The measurement describes the hosted repository, including default-branch history and recent issues. A branch's unmerged code does not become a default-branch commit when the workflow runs.

The job builds [OpenSSF Criticality Score v2.0.4](https://github.com/ossf/criticality_score/tree/v2.0.4), without checking out project code. Only the collector and the independent GitHub check receive the read-only job token. The upstream [issue collector](https://github.com/ossf/criticality_score/blob/v2.0.4/internal/collector/github/legacy/issues.go) counts both issues and pull requests over 90 days, so the job requests read access to both. The run summary contains the UTC measurement time, score and ten input values. The log contains the upstream JSON. Keep the run URL and date with a result. If collection fails or returns no record, record the score as unavailable.

Check the **Independent GitHub check** table in the run summary. OpenSSF [issue #840](https://github.com/ossf/criticality_score/issues/840) describes how v2.0.4 can return zero for multiple results when GitHub sends a next page without a last page number. The second check follows pagination for all updated items, the closed subset and issue comments. It stores only counts and compares comments per updated item to two decimal places. A mismatch produces a warning. The two queries also run a few seconds apart, so activity at the boundary can change a count. Keep the original output and the warning together. The check never replaces the score or changes its weights.

For a local check, install Go, put the Go binary directory on your path and supply a read-only GitHub credential through the environment variable `GITHUB_AUTH_TOKEN`. Keep it out of shell history and reports.

```sh
go install github.com/ossf/criticality_score/v2/cmd/criticality_score@v2.0.4
criticality_score -depsdev-disable -format=json https://github.com/shiv-tech/open-source-
```

Read `default_score`. The [upstream weights](https://github.com/ossf/criticality_score/blob/v2.0.4/internal/scorer/default_config.yml) cover project age and recency, contributor and organization counts, weekly commit frequency, releases, issue activity, comments and repository mentions in commit messages. Disabling the optional deps.dev collection leaves these default inputs in place. The mention count is a noisy proxy. It cannot establish how many repositories import SensorFlow.

OpenSSF [publishes historical data](https://github.com/ossf/criticality_score#public-data) separately. Absence from an older snapshot says nothing about the current value. The security practices measured by [OpenSSF Scorecard](https://github.com/ossf/scorecard) are a separate assessment. A workflow run, badge or local score cannot establish an outside program's eligibility decision.

## Interpret a change

Compare two dated runs with the same scorer version. The default formula uses bounded logarithmic inputs. An increase of one in a count has a smaller effect at higher values. Reviewing the raw inputs can explain why a score moved even when no code changed.

| Signal in the JSON | What to check |
| --- | --- |
| `created_since`, `updated_since` | Age and time since the [default branch tip was authored](https://github.com/ossf/criticality_score/blob/v2.0.4/internal/collector/github/repo.go) use whole 30-day periods. A recent update earns more credit. |
| `contributor_count`, `org_count` | The [contributor collector](https://github.com/ossf/criticality_score/blob/v2.0.4/internal/collector/github/legacy/contributors.go) includes unlinked authors in its count. For organizations it looks at public company fields among the top 15 contributors and skips bot logins. Neither number establishes how many independent people contributed. |
| `commit_frequency`, `recent_release_count` | The [GitHub collector](https://github.com/ossf/criticality_score/blob/v2.0.4/internal/collector/github/source.go) divides a year of default-branch commits by 52, even for a new project. It counts releases over 365 days and estimates from tags if no recent release is found. Verify actual distributions separately. |
| `updated_issues_count`, `closed_issues_count`, `issue_comment_frequency` | The [90-day window](https://github.com/ossf/criticality_score/blob/v2.0.4/internal/collector/github/legacy/constants.go) covers updated issues and PRs, the closed subset and comments per updated item. Items can age out. A closed item can be declined or duplicated. |
| `github_mention_count` | The [search](https://github.com/ossf/criticality_score/blob/v2.0.4/internal/collector/githubmentions/source.go) looks for the repository path in commit messages. It can count repeated references and miss private users or dependencies whose commits never mention the path. |

For each real integration, keep a link to a public dependency declaration or a consented report, the version used, the workflow it supports and a date when it was last verified. If the only evidence is a check inside this repository, record it as a compatibility test. Keep private information out of public issues.

## Review merged contributions

Use GitHub CLI and jq on Linux to list candidate authors over the trailing twelve months. Paginate closed pull requests and filter on the merge time so a recently edited old PR does not re-enter the window.

```sh
set -o pipefail
since=$(date -u -d '12 months ago' +%Y-%m-%dT%H:%M:%SZ)
gh api --paginate 'repos/shiv-tech/open-source-/pulls?state=closed&per_page=100' |
  jq -s --arg since "$since" '
    [.[][] | select(.merged_at != null and .merged_at >= $since)
      | select(.user.type == "User" and .user.login != "shiv-tech")]
    | group_by(.user.id)
    | map({author: .[0].user.login, pull_requests: map(.html_url)})
    | {candidate_count: length, authors: .}'
```

The list excludes the owner and accounts marked as bots. Check each author's relationship to the project and any automation accounts before reporting a count of external contributors. A deleted account may need manual review. An author's work in other repositories and any foundation role require separate evidence.
