# Public contribution preflight

The same Python check runs on the Git index, commit messages, outgoing commits,
and Skills pull requests. It flags recognizable private workspace paths,
annotated private repositories and contact details, labeled sensitive records,
private keys and common credential filenames. Public drafts, PR text, commit
messages and tag messages also flag unlabeled email addresses outside reserved
example domains or GitHub's attribution domain. Standard GitHub SSH clone
URLs are accepted. Labeled email and sensitive ID fields are checked within
nested YAML and JSON text. Git attribution fields are
independent of the content policy. Keep a dedicated secrets scanner in the
delivery path for provider tokens and other credentials.

## Set up a local checkout

Inspect existing hook configuration with `git config --show-origin --get core.hooksPath`
and the hooks in `git rev-parse --git-path hooks`. In a Skills checkout with
no existing hook setup, opt in with `git config --local core.hooksPath .githooks`.
If you already have managed hooks, call the three existing hook scripts from
that manager so the earlier checks still run. The push hook checks every new
commit it can distinguish from advertised destination history, including an
intermediate commit whose changes were reverted before the push. Use a full
clone for history checks.

Set `PUBLICATION_PRIVATE_TERMS_FILE` to an access-controlled local inventory to
check private project names, customer identifiers, addresses, and other known
terms. Keep one term per line, at least six characters each. Empty lines and
lines starting with `#` are ignored. Keep this file outside every Git repository
and out of CI, sync directories, fixtures and support records. A configured
inventory that cannot be read blocks the local check.

## Check every public draft

Pass the exact text of each title, body, comment, review or release note to the
checker immediately before using GitHub, the CLI or an agent tool. For example,
check a Markdown draft before posting it with the same file as the body.

```sh
python3 scripts/check_publication.py text < /path/to/draft.md
```

Treat any nonzero exit as a stop. Fix the private source locally, regenerate
the outgoing material, and run the check again. The checker reports a rule,
line number and, for Git, an object ID. Use the original local draft or inspect
the identified Git object directly in a private terminal.

Review screenshots, attachments, archives, and generated files for identity,
customer, credential, health, financial and internal infrastructure details.
Text rules can miss unlabeled information and novel formats. Use fictional
values and reserved domains when an example needs realistic structure.

## Where the checks run

- Local Git hooks block the action when installed. The Skills Merge Gate checks
  PR title, body, branch name, and introduced commit history. It uses the
  checker from the event's base commit after initial rollout. Changes to the
  workflow itself remain subject to independent merge policy review.
- GitHub accepts the PR text or uploaded branch before CI runs. Use the local
  preflight for the first publication and every edit.
- Direct browser/API comments, outside bots, binary content and attachments
  require a pre-send review or a separate publisher-side control. This check
  cannot retract copies from edit history, forks or downstream systems.
