# Maintainer release checklist

No release/image publication is performed just by preparing these files. CI on main pushes/PRs tests/builds only. Manual workflow runs also test/build without publishing. Pushing a stable version tag `vX.Y.Z` triggers the GHCR workflow, after its own tests and real CLI smoke succeed. Initial support is **linux/amd64 only**, not ARM/multi-platform. Stable version-tag publication also updates `latest` to the same tested image. Compose stays version-pinned.

1. Review code, licence/notices, example configuration and security limitations. Ensure no private account data, local .env, tokens or host-specific config is tracked.
2. Push reviewed source yourself and allow CI to pass. Check GitHub Actions/Packages permissions permit GITHUB_TOKEN package writes. Workflows use GitHub-hosted runners; never run untrusted PR code on a privileged self-hosted runner.
3. Verify the documented operator checks, including restart/recovery, scope exclusion and phone read-state. Record what remains unverified; do not infer payload membership only from completion timing.
4. Create/push a stable version tag pointing at the reviewed commit, e.g. `v0.1.0`. No GitHub release page is required. This is the publication action; it will push `ghcr.io/<owner>/<repo>:0.1.0` and update `:latest` to the same image if the workflow passes. No personal PAT is needed by the workflow.
5. Verify the workflow result and image digest; make the GHCR package public if anonymous pulls are intended (repository visibility alone is not a guarantee). Test pulling from the deployment host before switching it.
6. Set the literal `image:` in compose.yaml to the verified published version (or observed digest for immutable deployment). The planned initial reference is `ghcr.io/mattjgalloway/openclaw-whatsapp-proxy:0.1.0`. Run `docker compose config --quiet`, `docker compose pull` and `docker compose up -d`. Preserve the existing Compose project name, absolute DATA_DIR, .env and private data. Stop an older differently named stack first; never run two writers against one store. No re-pairing should be needed while the linked session remains valid.
7. Validate readiness/scoped reads and push. Roll back using the previous known image/source only after considering schema compatibility and a stopped-stack backup; do not blindly downgrade a migrated archive.

## Preparing the next version

Select a stable `X.Y.Z` appropriate to the change (patch for compatible fixes, minor for new features; describe compatibility changes explicitly, particularly while pre-1.0). Inspect existing local/remote tags before choosing an unused version; never infer publication from a local tag.

Update CHANGELOG.md with a versioned entry and update the literal image version in compose.yaml and matching README/installation examples. Commit the release preparation logically, e.g. `chore: prepare v0.2.0 release`. This does not itself publish. Leave maintainer review/pushing to the maintainer unless explicitly delegated; see ../AGENTS.md for commit and handoff conventions.

## Tagging a release

The maintainer runs these from the checkout after reviewing the clean tree and intended HEAD. Push main first and check CI/Docker results for that exact commit:

```sh
git push origin main
```

Then create/push the chosen unused version tag on that reviewed commit (initial-release example below; substitute the new version for later releases):

```sh
git tag -a v0.1.0 -m "Release v0.1.0"
git push origin v0.1.0
```

Tags must use `vX.Y.Z` with numeric components. Matching prerelease/malformed tags fail validation before build/publication. Branch pushes, PRs and manual runs never log in or publish, even if a manual run selects a tag. A GitHub release page is optional and does not trigger another build. Do not move an already published version tag; use a new version for changes.

## Dockhand

A released image lets Dockhand use pull-only `compose.yaml` and an absolute data bind without the source build context. Before a release exists, build from the full checkout with the same image reference as compose.yaml, following README.md. Dockhand adoption/Git-backed stack paths and private bind access must be checked for the installed version; retain existing project/data identity during handover.

## Updates

Update the wacli commit/base-image pins deliberately and review upstream migrations/CLI/webhook changes. Rerun unit/HTTP tests, synthetic Docker smoke and live operator acceptance as appropriate. Alpine package dependencies are not fully version-locked. Supply-chain provenance/SBOM, automated dependency scanning and multi-architecture builds are future work, not supplied guarantees.

Official workflow reference: https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images . Python CI and Docker validation are separate workflows. The Docker workflow uses checkout, Buildx, metadata and build/push actions to build and load the image, then runs the real CLI smoke test. Only a stable version-tag push enables the login action and pushes that exact loaded image with Docker CLI; it does not rebuild after testing. Python tests are repeated in the Docker workflow so publication cannot bypass them. No main/PR/manual run publishes images, while stable version-tag runs publish both the version and latest tags.


## wacli dependency policy

The initial source pin is 7af3255508e80170921dbebceda6eb3b4d0197cc, newer than v0.27.0. No required post-release feature baseline has been established. Do not silently change the dependency as part of unrelated work; assess compatibility when selecting the next stable release.

Prefer reviewed stable wacli releases for subsequent dependency updates, pinned to their exact Git commit (record both tag and SHA). Never resolve floating HEAD/latest during builds. Make each upgrade a dedicated dependency commit, review upstream CLI/webhook/change-journal and archive migration changes, then run unit tests and the real CLI smoke against the resulting image. Verify scoped live reads, push and phone read-state on an operator deployment before adopting the new proxy image. Record the wacli tag/SHA in release notes. Publish a new proxy image version; existing versioned images/deployments do not auto-upgrade. Back up the stopped stack first and assess migration compatibility before any rollback. If an unreleased fix is necessary, document the exact reason and replacement stable release plan.
