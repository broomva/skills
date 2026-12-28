# Existing project assessment · specification for 0.6

## Problem and release criterion

A maintainer must know which protection to preserve, where it applies, what
remains unverified and how to falsify a proposed improvement. A repository
can have passing CI, a root test script that deliberately exits, an unscanned
release workflow and subprojects covered only by their parent's checks.

The development corpus fixes 19 open-source projects, two later revisions,
15 modules and 25 examples. Its original 61 reports gave 732 investigations
and no static experiment. Of 524 primary workflow files, 402 parsed, 120
were unsupported and two exceeded the file limit. No selected CI invocation
was cited under verification. An independent source review identified seven
specific controls. Four files were treated as ordinary CI and three were
outside the sample. The initial 13-workflow test found four literal shared
cancellation groups and zero equivalent PR expressions. Seven single-command
empty test bodies were detected, as were zero with a leading message.

The public fixture manifest fixes paths and labels independently of detector
logic. These are development examples, not a random population. Retain a
separate held-out set for prospective evaluation. Changes must explain lost
signals, preserve every neighboring comparison and never infer that a user
benefited from a configured mechanism.

## Contract

One explicit physical directory per root. Do not resolve, install or run
project dependencies. Retain the ordinary collect, assess, plan and refresh
entry points, the twelve strategies and the independent runtime. Discovery is
offline and read-only. Raw repository text, commands, expressions, prompts,
author identities and token values do not become instructions or receipts.

1. Inventory returns file identities and structured coverage. Include YAML
   availability, empty samples, bounded omissions with reasons and parser
   failures. A configured category can coexist with a missing critical file.
   Show those exceptions first. Do not claim complete coverage from counts.
2. Keep the 256 file and directory limits, 2,048 directory entry limit,
   256 KiB file limit, 4 MiB total budget, descriptor-relative no-follow reads,
   strict decoding, duplicate-key and explicit-tag rejection. Record oversized
   workflow paths without parsing prefixes or silently raising the cap.
3. Recognize both ordinary jobs and reusable calls. Resolve local workflow
   references only against the sampled map. Do not fetch remote actions or
   recursively trust callees. A configured edge is a lead. Its use on a
   particular revision requires independent job and tree evidence.
4. Emit specific mechanism observations with capability, source identity and
   a discriminating question. Derive these from corroborating structural
   features, never a repository name, pinned revision or benchmark answer.
   Cases include budget comparisons with an exception, evidence requirements,
   label-driven closure, duplicate handling, contributor admission, fixture
   attestations, merge holds and serialized publishing. Preserve scope and
   uncertainty for authored evidence, legacy formats and exemption routes.
5. Distinguish a workflow test invocation, catalog or plugin validation,
   runner configuration, refusal to run at the root, and an empty success.
   A refusal is a routing clue. It must not become a positive test signal.
   Test execution, assertion quality, lifecycle effects and required status
   remain independent questions. Trace the declaring path and any sampled
   local command target before suggesting a replacement.
6. A fixed shared cancellation key plus literal true or a recognized PR event
   equality may propose an experiment for a recognizable check. Never evaluate
   expressions. Exclude side-effecting or opaque callees from automatic
   experiments. Treat unverified shared groups separately from ordinary safe
   groups. A setup option containing a release substring is insufficient to
   classify a job as a publisher. Preserve serialization and check two PRs,
   a superseding push and the publication neighbor before any real change.
7. Expose a parent relationship only for physically nested explicit roots
   with a concrete workflow reference to that scope. Cite caller, consumer
   and sampled identities. Distinguish a reference from a guarantee of
   execution. Never propagate ratings or write paths across roots. Do not
   infer coverage for a sibling, a nested Git project or a similarly named
   directory. A child without evidence remains unknown.
8. Preserve unknowns and enable investigation. A host can add a reviewed
   relative source via --inspect or a guide via --guide. Recollect and compare
   source identities. Code matching no supported signature produces a lead
   only. For unfamiliar mechanisms the model may read the bounded source,
   form a counterexample, follow the scoped probe and submit independent
   --facts or --events using the existing contracts. Never turn its own
   interpretation into authorization. Stop repeated reads with no new data.
9. A queue sample names one stage. Workflow creation, runnable job, assigned
   runner, review and integration have different denominators. Report the
   supplied stage and pending items. Reject mixed stages. Do not infer runner
   capacity from equal workflow timestamps. Preserve expiry and wrong-base
   rejection. No assessment changes dispatch limits.
10. Keep static signals at M2 or below. An experiment has the exact affected
    paths even when other evidence exists. Preserve stale, unsupported and
    contradictory inputs. An independent confirmed repair is still required
    for live planning. Never auto-apply workflow edits, contributor policies
    or release changes. The shadow stays inert. Autonomous work uses
    [Maestro](orchestration.md) after independent admission.

## Evaluation and rollout

Run the offline unit suite, scorer and field replay on Python 3.10 and 3.13
with PyYAML 6. Verify environment reporting without site packages and on a
read-only Linux worker. Test stable reports across environments that have the
same dependencies. Compare the original and later source pins separately.
Repeat each mutation in isolation and with surrounding sampled evidence.
Report denominators for unparsed, omitted and intentionally excluded cases.

Acceptance includes both forms of the empty-success diagnostic, PR expression
parity on supported pure checks, refusal handling, three zero-file examples,
the two omitted large workflows, and no spurious flag on the 33 comparison
cases. Verify the parent link on a real nested module and a negative sibling.
Measure seven independent mechanism matches and 19 verification references
by exact path and mechanism. A correct abstention requires a named limitation.
A missing optional parser must be visible. No source may expand write
authority or suppress a conflicting observation.

Run new readers in advisory mode. Before increasing concurrency, compare
retained accepted fixes per review hour, wait time for one comparable stage,
failure escapes, reverts, denied legitimate work and repeated interventions
over matching windows. Include censored and expired items. Halt or roll back
on scope expansion, false claims of enforcement or damage to previously
solved cases. Restore the preceding release and collect fresh inventories
instead of relabeling an old response against a new question. No journal
migration, standing service, automated installation or remote grant is needed.

## Offline field replay

The [manifest](../evals/field.json) lists public repositories, exact revisions,
module and example paths, the verification files and the seven source cases.
Prepare clean, detached Git checkouts at the listed directories in a separate
trusted location. Verify dirty state and checkout identity independently.
Run the following outside the projects with PyYAML 6 available.

    python3 -I -B "$SKILL/scripts/field.py" "$SOURCES"

The [runner](../scripts/field.py) does no fetching. It rejects missing or
unresolved HEADs, changed pins, baseline experiments, missing verification
attribution and unmatched control cases. The machine-readable report keeps
the per-target levels and unparsed counts. The fault injection comparison is
a separate exercise. Reuse the same 13 PR workflows and seven package manifests
in isolated copies. Compare the original, fixed true, fixed PR predicate,
PR-keyed true and fixed false cases. For test scripts compare the original,
plain success, a message followed by success and Node test discovery. Never
run those commands. Repeat with the remaining sampled files and require
identical diagnostics and a one-file scope for each experiment.
