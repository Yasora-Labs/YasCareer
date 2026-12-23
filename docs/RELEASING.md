# Releasing YasCareer (feeds the in-app updater)

The app checks `https://api.github.com/repos/<owner>/<repo>/releases/latest` (constant `UPDATE_REPO` in
`src/yascareer/updater.py`, override with `YASCAREER_UPDATE_REPO`).

1. Bump `version` in `pyproject.toml` and `__version__` in `src/yascareer/__init__.py`; update `CHANGELOG.md`.
2. Tag `vX.Y.Z` (semver; `-beta.N` marks a prerelease, which only the "Include beta releases" toggle sees).
3. `scripts/release_assets.sh` builds `yascareer-X.Y.Z-py3-none-any.whl`, the sdist and `SHA256SUMS`
   (`shasum -a 256` format, one line per asset, file names without a path). It prints the `gh release create` command; it does not publish.
4. Release notes are the release body (shown in the update dialog, first 4000 characters, plain text).
5. Publish as a normal release (not draft). The updater needs the `.whl` and `SHA256SUMS` assets; it refuses to
   install if the wheel's SHA256 differs from the SHA256SUMS line.

Private repositories: unauthenticated API calls return 404, so tokenless updates need public releases
(public repo or a public releases-only mirror). Until then a user can add a read-only token in
Settings > Updates (stored in a 0600 file next to the database; no token is ever bundled).

What an update does: download to a temp dir, verify SHA256, copy the database to `update-backup/`, run
`pip install --upgrade <wheel>` in the app's own Python environment, ask for a restart. The backup is deleted on
the first successful launch of the new version; if the new version does not take effect, Settings offers
"Restore data backup". User data lives outside the package, so it is never replaced.
The PWA refreshes by itself: `sw.js` is served no-cache and its cache name changes with each release.
