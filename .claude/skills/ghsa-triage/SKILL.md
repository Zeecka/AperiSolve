---
name: ghsa-triage
description: Triage AperiSolve's GitHub Security Advisories — for every new report in `triage`, reproduce it, and if it is real fix it, release a patch, verify prod, accept the advisory with the patched version and request a CVE, then draft the reply to the reporter. Also publishes drafts whose CVE has been assigned. Use when the user says "ghsa-triage", "check the security advisories", "triage the GHSA", or when a scheduled sweep runs.
argument-hint: "[GHSA id] (optional: one advisory only)"
allowed-tools: [Bash, Read, Edit, Write]
---

# ghsa-triage — new GHSA → verdict → fix + release → CVE → reply

Built for an unattended 12-hourly run. Running this skill **is** the go-ahead
for the fix, the release and the CVE request. Most runs find nothing and stop
at step 1.

## Facts (don't re-derive)
- Repo `Zeecka/AperiSolve`. GitHub calls are plain REST through the `api`
  helper and mode-600 curl config of the `deps-bump` skill. Never put a token
  on a command line.
- Advisory states: `triage` (new report) → `draft` (accepted) → `published`;
  `closed` = rejected. `PATCH /security-advisories/<id>` changes state,
  description, severity and `vulnerabilities`; `POST /security-advisories/<id>/cve`
  requests a CVE (202, assigned later as `cve_id`).
- **There is no API to comment on an advisory.** The reply to the reporter is
  drafted as text for the maintainer to paste. Maintainer findings go into
  the advisory description under `## Maintainer notes`.
- Package entry: `{"ecosystem": "pip", "name": "aperisolve"}`, range
  `>= <first affected>, <= <last affected>`, patched = the release you cut.
- Reproduce against the **published image** `ghcr.io/zeecka/aperisolve:<prod
  version>` in a throwaway container: `docker run --rm --network none ...`.
  Not against production, and not with a local build.

## 1. Check — stop here if nothing is pending
```sh
api '/security-advisories?per_page=100' | python3 -c 'import json,sys; [print(a["ghsa_id"], a["state"], a["cve_id"], a["summary"][:80]) for a in json.load(sys.stdin) if a["state"] in ("triage","draft")]'
```
- No `triage` advisory, and no `draft` whose `cve_id` is set → report
  "nothing pending" and stop.
- A `draft` with `cve_id` set and its `patched_versions` already released →
  step 8 only.

## 2. Read and locate
For each `triage` advisory (oldest first, one at a time): read the whole
description. Map every claim to a `file:line` in `main` and in the reported
version. Note the claims you cannot locate.

## 3. Verdict — reproduce, don't reason
Build the smallest proof the claim needs (a forged input, a harmless marker
file instead of a real payload) and run it in a container of the current prod
image. Record command and output.
- **Not reproducible / not a vulnerability** (needs a setting we don't ship,
  self-inflicted, out of the threat model): do not close it. Draft the reply
  with the evidence (step 7) and report it as `needs-decision`.
- **Real**: also check for siblings the report missed — same sink in other
  analyzers, the same input reaching another path. Fix them in the same patch.
- Find the first affected release (`git log --diff-filter=A` of the culprit
  file, `git tag --contains`).

## 4. Fix
Smallest change that removes the root cause, plus a regression test that
**fails on `main` and passes on the fix** (run it both ways and keep the
output). Replay the proof of step 3 against the prod image with the patched
code mounted read-only over `/app/aperisolve/...`: the attack must fail and the
legitimate case must still work. Branch, PR, wait for `lint.yml` to go green,
merge — as in `deps-bump` steps 4-5. Keep the PR body short: the advisory is
still private.

## 5. Release and verify
`deps-bump` steps 6-9: patch release, watch `release.yml` to the end of
`deploy`, then `.claude/skills/deps-bump/prod-smoke.sh <X.Y.Z>`; roll back on failure. Release
notes: a `## Security fix` heading, a user-level description of the fix, the
GHSA id, thanks to the reporter, and the compare link.

## 6. Accept the advisory and request a CVE
After prod is verified:
- `PATCH` the advisory: `state: "draft"`, the `vulnerabilities` entry (range +
  patched version), corrected severity if needed, and append to the
  description a `## Maintainer notes` section: confirmed or partially
  confirmed, corrections to the report, siblings found, affected versions,
  the fix and its PR, a workaround.
- `POST /security-advisories/<id>/cve` and expect 202.
- Do **not** publish yet: step 8 does it once the CVE is assigned.

## 7. Reply to the reporter
Draft a short reply in English, signed `Zeecka`: thanks, verdict, what was
fixed and in which version, corrections to the report, CVE requested,
publication once assigned. Hand it to the maintainer to paste in the
advisory's comment thread.

## 8. Publish
For each `draft` advisory with `cve_id` set and its patched version deployed:
`PATCH` `{"state": "published"}`, then read it back.

## 9. Report
Per advisory: id, verdict with the reproduction evidence, root cause
`file:line`, fix commit/PR, version + `release.yml` run id + smoke result, CVE
request status, and the reply text. Plus the advisories published in step 8.
