# Versions and releases

The app version lives in `backend/app/version.py`. It is shown in the dashboard
footers, on the Help page, at `GET /version` and in `GET /health`.

## Releasing a version

1. Move the entries under `## [Unreleased]` in `CHANGELOG.md` into a new section
   `## [X.Y.Z] — YYYY-MM-DD` (leave an empty `## [Unreleased]` above it).
2. Set `VERSION = "X.Y.Z"` in `backend/app/version.py`.
3. Merge to `develop`, then create the tag, either way:
   - **On GitHub** (works from a phone): *Releases → Draft a new release → Choose a
     tag*, type `vX.Y.Z`, choose **Create new tag on publish**, set the target to
     `develop`, then **Publish release**. Leave the notes empty.
   - **With git**: `git tag vX.Y.Z && git push origin vX.Y.Z`.
4. The **Release** workflow checks that the tag matches `version.py`, takes that
   version's changelog section as the notes and publishes the release, or fills in
   the notes of a release created on GitHub.

The in-app **Help → What's new** page reads the same `CHANGELOG.md` sections.
Use semantic versions: a new feature raises the minor number, a fix the patch.
