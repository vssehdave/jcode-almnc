use super::*;

pub(super) fn build_release_prompt(
    before_bump_instruction: &str,
    release_instruction: &str,
) -> String {
    let mut prompt = build_commit_push_prompt();
    prompt.push(' ');
    prompt.push_str("Then cut a release. Find the last published release tag (gh release list --exclude-drafts --exclude-pre-releases, or git describe --tags --abbrev=0 if no draft tags exist) and review everything that changed since it to pick the semver bump: patch for fixes and small internal changes, minor for new features, major only for breaking changes. ");
    if !before_bump_instruction.is_empty() {
        prompt.push_str(before_bump_instruction);
        prompt.push(' ');
    }
    prompt.push_str("Bump the version in the root Cargo.toml, refresh Cargo.lock (for example with cargo check), and, if the repo has a changelog/ directory, write a user-facing changelog entry changelog/v<version>.json following changelog/README.md (translate all commits since the last published release into user-visible effects, skip internal-only changes, update changelog/index.json, and if changelog/discord/v<version>.json exists, update it to cover the same changes or remove it so Discord posts the full release notes automatically; when there are visual or UI/design changes, separate them into a dedicated **Visual & UI** section and capture real before/after TUI frames from the previous vs. new build using half-width `client:cells:64x34` captures, compose a side-by-side PNG with `scripts/compose_before_after.py --before-cells ... --after-cells ...` into `changelog/discord/v<version>-before-after.png` (so both halves combine into a normal screenshot width with automatic diff highlight boxes), inspect the generated PNG with the `read` tool to verify visual quality before attaching, and attach it via the `attachments` array in `changelog/discord/v<version>.json`). Commit the version bump together with the changelog entry as one release-metadata commit, and push. ");
    prompt.push_str("Record the exact SHA of the pushed release-metadata commit on main/master. Before pushing the release tag, wait for repository CI on that exact SHA to complete successfully and verify every mandatory check and job is green. Recheck that HEAD still matches that SHA and the worktree is clean. Stop on missing, pending, skipped, cancelled, or failed checks. Never bypass CI prerequisites with flags, environment variables, manual tag pushes, or direct release publication. ");
    prompt.push_str(release_instruction);
    prompt.push_str(" Keep the release stage-only on a draft until every Windows asset is staged. Wait for the release workflow to finish full publication, then verify every required platform asset, signatures, checksums, published release downloads, and installer smoke checks before reporting success. Distinguish staging or a triggered workflow from completed publication. Do not force-push or move existing tags. Finally, report the new version, the commits created, the exact-SHA CI result, the tag push, and the verified release status.");
    prompt
}

const WINDOWS_TAG_INSTRUCTION: &str = "Then push tag v<version> only after the pushed release-metadata exact-SHA CI gate is green, without any local build. The tag triggers .github/workflows/release.yml, which builds, signs, checksums, and publishes the Windows x86_64 and aarch64 assets; leave publication gated on those remote checks and monitor the run with scripts/watch_release_run.sh <run-id>.";

pub(in crate::tui::app) fn build_fast_release_prompt() -> String {
    build_release_prompt("", WINDOWS_TAG_INSTRUCTION)
}

pub(in crate::tui::app) fn build_fast_macos_release_prompt() -> String {
    "This fork builds and releases Windows only (see RELEASING.md), so there is no macOS release path. Do not commit, tag, or build anything for macOS. Tell the user to run /remote-release for the Windows release instead.".to_string()
}

pub(in crate::tui::app) fn build_remote_release_prompt() -> String {
    let jcode_release = build_release_prompt("", WINDOWS_TAG_INSTRUCTION);
    format!(
        "First identify the repository in the current working directory from its git remote, release documentation, package manifests, existing tags, and CI workflows. Only use the following Jcode-specific procedure when this is the Jcode self-development repository and .github/workflows/release.yml exists: {jcode_release} Otherwise, use the repository's own established release conventions. Inspect its release documentation, workflows, scripts, manifests, tag format, and recent releases before changing anything. Make logical commits for current work without disturbing unrelated changes and push them normally. Determine the next version from this repository's versioning scheme and user-visible changes, update only the version files and changelog formats it actually uses, validate the metadata, commit and push it, verify successful exact-SHA CI with every mandatory job green for that pushed release-metadata commit, then trigger the repository's documented remote release mechanism. Wait for full publication and verify published downloads and installer smoke checks before claiming success. Prefer a tag-triggered or workflow-dispatch CI release that performs builds and publication remotely. Do not assume the project uses Cargo, changelog JSON, or v-prefixed tags. Do not build release artifacts locally unless this repository explicitly requires it and no remote release path exists. Never force-push, move an existing tag, bypass remote release gates, or invent a release process. Report the detected release convention, version, commits, tag or workflow invocation, and remote release status."
    )
}
