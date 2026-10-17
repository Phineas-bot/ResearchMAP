# ResearchMAP 1.0.0 release checklist

Issue #44 (RM-093). Each acceptance criterion links to the proof. The release is the git tag `v1.0.0`, created only after the owner signs below. The evidence behind every item is in [v1.0.0-evidence.md](v1.0.0-evidence.md).

## Acceptance criteria

- [x] **A clean, documented environment runs the complete V1 stack and the deterministic demonstration seed.**
  - The [operator guide](../development/operator-guide.md) covers setup from a clean machine, and [demonstration data and journeys](../development/demo-data.md) covers the seed.
  - The seed ran on fresh stacks locally (38 works, 28 accounts) and in CI on `d6451dd`.
- [x] **Automated journeys prove proposal to ResearchWork, submission with correction and review, authorized discovery and coverage, and governed public publication.**
  - `tests/e2e/journeys.py`, 4 of 4 passing. CI passed on `d6451dd`; the local run on this release is in the evidence.
- [x] **The V1 scope matches what shipped.** [v1-scope.md](../product/v1-scope.md) lists RM-094 to RM-116 (#134).
- [x] **Operator and user guidance covers setup, backup, recovery, common failures and safe shutdown.**
  - The [operator guide](../development/operator-guide.md) and the [recovery runbook](../development/recovery.md) cover operators.
  - The in-app user guide at `/docs` covers people using the application (RM-116).
- [x] **The security review covers every change since RM-092, and the recovery drill ran again on the current schema.**
  - The [security review](../security/v1-release-review.md) has addenda for RM-098, RM-099 and RM-093, which cover RM-094 to RM-116. No open findings.
  - The [recovery drill of 2026-10-17](../development/recovery-evidence/2026-10-17-drill.md) passed.
- [x] **Release evidence lists exact versions, commands, results, accepted exceptions and known limitations, under the release profile.** See [v1.0.0-evidence.md](v1.0.0-evidence.md).
- [x] **`CHANGELOG.md` records 1.0.0.** See [CHANGELOG.md](../../CHANGELOG.md).
- [ ] **The owner has signed the release gate; then, and only then, `v1.0.0` is tagged.** See below.

## Human release gate

**Accepted exceptions:** the owner accepts the exceptions and known limitations listed in the evidence. The main ones:

- **CI:** GitHub Actions could not run for this release because of a billing block (owner decision, 2026-10-17). The release is verified by local runs of every CI check.
- **Single machine:** V1 is proven as a single-machine Docker Compose deployment, not a production topology.
- **Cloud AI:** it is approved for demonstration data only (ADR-017).
- **Backups:** V1 does not schedule, encrypt or copy backups off the machine.

**Sign-off:**

| | |
| --- | --- |
| Release | ResearchMAP 1.0.0 |
| Commit to tag | The merge commit of this release's pull request on `main` |
| Signed by | |
| Date | |
| Decision | Approved / Not approved |

**After sign-off, on the merge commit:**

```bash
git tag -a v1.0.0 -m "ResearchMAP 1.0.0" <merge commit>
git push origin v1.0.0
```

Record the tag and the commit in issue #44, then close it.
