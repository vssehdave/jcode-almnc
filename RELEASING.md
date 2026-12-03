# Releasing jcode

This fork builds and releases Windows only.

Official releases have two gates: **successful CI for the exact tagged commit** and **a complete platform asset set before publication**. Local preparation can save build time, but it does not bypass either gate. `.github/workflows/release.yml` owns final publication.

## Opt-in v1 preview channel

The separate `.github/workflows/preview.yml` pipeline is **enabled by default** on
canonical master. No repository variable setup is required. For an emergency
opt-out, set repository Actions variable `JCODE_V1_PREVIEW_ENABLED=false` and
cancel any running preview workflow. Removing the variable or setting it to
anything other than the literal `false` restores publication. The publisher also
stops automatically once the exact stable `v1.0.0` tag exists, including builds
already in flight. At v1 launch, keep the variable `false` and retire this
preview workflow. Publication being enabled does not opt users in.

**First-time bootstrap:** current stable binaries do not implement `--channel`.
Download the matching architecture archive from a preview's GitHub release,
verify it against `SHA256SUMS`, and extract the entire archive into a separate
directory. Run the extracted binary explicitly by its full path (the `.exe`),
not the old stable `jcode` on PATH. Using that preview binary's path in place of
`jcode`, run `jcode update --channel preview` to persist the opt-in. Future
preview updates can use the same command. To roll back, run the preview binary
with `update --channel stable`, or reinstall the current stable release. Stable
users are never automatically upgraded to previews.

Each push to canonical `1jehuang/jcode`'s `master` starts a cancellable **15-minute
quiet period**. A newer push cancels the old wait and any obsolete builds. After
the quiet period, the workflow rejects superseded SHAs and uses the same
`scripts/check_release_ci.py` exact-commit push-CI gate as stable releases. It
builds two required archives, Windows x86_64 and aarch64. Windows preview
binaries are currently **unsigned experimental builds**, not signed stable
releases.

The binary version is `v1.0.0-preview.N`, supplied through the existing
`JCODE_BUILD_SEMVER` release-build environment, without changing Cargo package
versions. Every binary must report that preview version before upload.
`N` is the workflow run number, so cancellations/failures leave intentional gaps.
Rerunning a workflow does not allocate another number. If its tag already exists,
publication refuses to overwrite it. Push a new commit to obtain a new number.

Only after **both builds succeed**, the publisher rechecks exact-SHA CI,
creates a new tag on that SHA using only `GITHUB_TOKEN`, and stages all archives
plus `SHA256SUMS` on a draft prerelease. It verifies the complete remote asset
inventory and sizes, then checks the current master SHA **immediately before**
publishing with `--prerelease --latest=false`. A failed, cancelled, stale, or
incomplete attempt cannot publish. An interrupted attempt may leave its own
unpublished draft/tag, which is not reused or silently deleted.

Preview publishing never updates stable download metadata, Cargo versions,
package registries, or the stable release pipeline. Stable `release.yml`
excludes preview tags at both its tag trigger and its entry job, including manual
dispatches. `GITHUB_TOKEN`-created tags/releases do not recursively trigger
workflows. Following successful publication only, an explicit dispatch invokes
the existing Discord announcement workflow. Previews use a separate clearly
labeled **v1 Preview · opt-in** message containing the release download link,
opt-in command, and stable-return command. Stable announcement formatting is
unchanged, and per-tag concurrency and recorded announcement markers still
prevent normal duplicate posts.

Run the publication and workflow regression checks without network writes:

```bash
python3 scripts/test_preview_release.py
python3 -m unittest -v scripts/test_post_discord_release.py
python3 tests/test_release_ci.py
actionlint -shellcheck= .github/workflows/preview.yml .github/workflows/release.yml
```

## Normal release procedure

1. Prepare and commit the version bump in `Cargo.toml`, `Cargo.lock`, and the changelog.
2. Push the release commit to `master` (or `main` where applicable) **without pushing a release tag**.
3. Wait for `.github/workflows/ci.yml` to succeed for that exact commit. A green parent, pull request run, different SHA, or older successful attempt is not sufficient.
4. Push the release tag only after that CI run is green. Verify first:

   ```bash
   python3 scripts/check_release_ci.py "$(git rev-parse HEAD)" \
     --repo 1jehuang/jcode --timeout 0
   ```

   The check exits nonzero if CI is pending, missing, failed, cancelled, or cannot be queried. Wait for successful CI and retry. The tag version must match the committed `Cargo.toml` package version.
5. Watch the tag-triggered release workflow. Do not announce or manually publish a partial draft. Publication waits for all required Windows builds, signing, checksums, and provenance.

   Use `scripts/watch_release_run.sh <run-id>` to monitor it to completion. Its default four-hour budget covers the 150-minute Windows build timeout plus finalization and runner queues. A successful v0.97 recovery run took about 71 minutes, so a short wait is not evidence that a release is stuck. Every completed non-success conclusion is reported immediately.

The workflow independently repeats the exact-SHA CI check before building or creating its draft, so a tag pushed early does not bypass the gate.

### Exact-SHA CI evidence

`scripts/check_release_ci.py` selects the latest exact-SHA `push` run of `ci.yml` on `main`/`master`, checks the latest attempt, and requires the run and these mandatory jobs to have completed successfully:

- Quality Guardrails
- Build & Test (windows-latest)
- Windows ARM64 Release Configuration

It checks run identity, paginated job results, and confirms the attempt did not change during verification. Missing or skipped mandatory jobs, ambiguous evidence, API failures, and unsuccessful conclusions cannot authorize a release. `--timeout 0` is used to reject immediately rather than tagging while CI is pending. The workflow uses a bounded wait for its own independent gate.

### Why the pre-tag gate is necessary

On October 14, 2026, release commit `5205cdf6fde97e07775b9a491bdd4153ab25f095` was created at **18:44:10 UTC**, and `v0.98.0` was tagged at **18:44:12 UTC**. Its exact-SHA CI run `38617673934` was not created until **18:44:13 UTC** and ultimately failed. The release workflow run `38617680965` started at **18:44:16 UTC** and failed as well.

All publishing now requires the successful exact-SHA preflight before tag creation. Existing tags are not moved or deleted by this procedure.

## CI release workflow

A pushed `v*` tag triggers `.github/workflows/release.yml` in the canonical `1jehuang/jcode` repository:

```text
Tag push (after successful exact-SHA main/master CI)
    |
    +--> create-release
    |      Validate immutable tag/source identity
    |      Recheck exact-SHA CI and mandatory jobs
    |      Verify frozen dependency resolution (Cargo.lock)
    |      Create/update hidden draft and release notes
    |
    +--> build-windows --> publish-windows
    |      Windows x86_64 and ARM64 builds
    |      Azure Artifact Signing and Authenticode verification
    |      Upload signed executables and archives to draft
    |
    +--> release (after Windows jobs reach terminal states)
           Require the complete Windows asset set
           Attach all final assets
           Generate/upload SHA256SUMS and release-provenance.json
           Publish the completed release
           Download/verify every public asset, checksum, and provenance
           Queue Discord announcement
```

### Required assets

Publication requires all four Windows files:

- `jcode-windows-x86_64.exe` and `jcode-windows-x86_64.tar.gz`
- `jcode-windows-aarch64.exe` and `jcode-windows-aarch64.tar.gz`

A missing asset fails finalization and keeps a new release as a draft. Successful builds alone are not enough. `SHA256SUMS` covers the final archives, Windows executables, and provenance file.

After making the complete release public, the finalizer downloads the actual public assets and verifies their hashes and exact-SHA unpatched provenance before announcements. Repeat that verification when checking a release manually:

```bash
python3 scripts/verify_public_release.py v0.98.1 --repo 1jehuang/jcode \
  --sha "$(git rev-parse 'refs/tags/v0.98.1^{commit}')"
```

The verifier requires all four Windows files plus `SHA256SUMS` and `release-provenance.json`, nonempty uploaded assets, a checksum manifest covering exactly the published files, and provenance matching the expected immutable tag commit. It never executes or extracts downloaded binaries. Use `--directory <new-directory>` to retain the verified downloads. A failed post-publication verification blocks the workflow's downstream announcement steps, but does not automatically make an already-public release private.

### Windows signing prerequisites

The one-time setup is documented in [docs/WINDOWS.md](docs/WINDOWS.md#enable-authenticode-signing). The release repository needs:

- Secrets: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`
- Variables: `WINDOWS_SIGNING_ENDPOINT`, `WINDOWS_SIGNING_ACCOUNT`, `WINDOWS_SIGNING_CERTIFICATE_PROFILE`
- Emergency override only: `WINDOWS_SIGNING_REQUIRED=false`, which is not suitable for an official signed Windows build

Before announcing Defender or SmartScreen remediation, download both public Windows executables and confirm `Get-AuthenticodeSignature` reports `Valid`.

At v0.98.1 publication, the repository had `WINDOWS_SIGNING_REQUIRED=false` and no Azure signing credentials or account configuration. Its Windows executables are unsigned, not Authenticode-verified. Release notes now disclose the actual signing mode, including this override. To enable signed future releases, an administrator must provision the Azure identity and signing account/profile listed above and remove the override. Do not claim that a successful packaging job proves signing occurred.

### Existing-tag recovery

Normal retries still require successful CI on the existing tag's exact SHA. A newer green master commit does not authorize an older failed tag. Reviewed source recovery is a separate, explicitly constrained workflow-dispatch path with provenance. Do not retag an existing version or broaden recovery permissions as part of a routine release.

For a **workflow-only defect** with an unpublished draft and already-green exact tagged source, commit and review the workflow fix on `master`, then dispatch the corrected workflow against the unchanged tag with `recovery=none`:

```bash
gh workflow run release.yml --ref master -f tag=v0.98.1 -f recovery=none
```

This rebuilds all platforms from the original tag, repeats the exact-tag-SHA CI check, and records the separate workflow commit in provenance. It refuses a public release or a version older than an already-public successor. A rerun of the old failed run uses its old workflow definition, so it cannot pick up a committed workflow fix. Wait for signing, complete assets, public downloads, and installer checks before calling the retry successful.

The optional `recovery-preflight` job is intentionally skipped for unpatched releases. Every downstream job that must still run needs an explicit status-check expression. In particular, Windows signing uses `always()` plus successful direct dependency results, preventing a skipped recovery ancestor from suppressing signing without allowing failed Windows builds through.

## Release gate regression checks

```bash
python3 tests/test_release_ci.py
python3 tests/test_verify_public_release.py
```
