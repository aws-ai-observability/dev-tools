# Release procedure

Run both SDK suites, formatting/type checks, API snapshots, generated files, dependency audits,
upstream Docker integration and custom-image checks. Build Python through its sdist, install the
wheel outside the checkout, and install the npm tarball with peer dependencies. Review the
changelog, stability contract, benchmarks and deployment limitations. `test_distribution_versions_match`
checks the three distribution versions and npm lockfile/source constant.

Push a reviewed branch and wait for **all** PR workflows, including security and Collector image
jobs. Merge with a merge commit to retain the focused implementation history. Wait for main's
checks on the merged commit before creating release tags on that commit:

- `v1.0.0`: GitHub source release and wheel/sdist/npm tarball assets with SHA256SUMS.
- `py-v1.0.0`: Python trusted publishing to PyPI via the `pypi` environment.
- `ts-v1.0.0`: npm trusted publishing via the `npm` environment.
- `collector-v1.0.0`: tested/scanned GHCR amd64 image with build provenance and SBOM.

Verify every publisher's result and check the registry version/digest. Attach immutable built
assets and checksum manifest to the GitHub release. Do not report registry publication based
only on tag creation. If a registry rejects authentication, retain the release artifact, record
the failed workflow and repair its trusted-publisher settings before retrying; never move the
version tag or publish different bytes under the same version. npm can retry with the existing
`release_tag` workflow input. For historical versions, run the current workflow with
`release_tag=ts-v0.4.0` and `dist_tag=release-0.4.0` (substituting the intended version); this builds the
original immutable tag without moving `latest` backwards. Use `latest` for the current release. Dist-tags must not parse as SemVer ranges;
`v0.4.0` is rejected by npm, while `release-0.4.0` is valid.
Push release tags individually: GitHub does not emit tag-push events for a batch of more than
three tags. Existing tags can instead be dispatched explicitly with `gh workflow run --ref TAG`. Python can rerun a failed publish job, and Collector can rerun its
failed workflow. Avoid concurrent publishes for the same version.

The npm trusted publisher must name organization `aws-ai-observability`, repository `dev-tools`,
workflow `release-typescript.yml`, environment `npm`, and allow direct publishing. See
[npm trusted publishing](https://docs.npmjs.com/trusted-publishers/). The publisher needs current
npm with Node >=22.14 on GitHub-hosted runners; do not configure a dummy authentication token.
PyPI must trust `release-python.yml` and environment `pypi`. GHCR publication uses the workflow's
short-lived package-write token. Registry account configuration is external to repository CI.

Rollback means pinning the previous version and image/config in consuming deployments. Published
package versions and release tags are immutable; corrections require a new patch version.
