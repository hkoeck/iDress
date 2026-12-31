# Operations

How the author builds, releases and runs iDress. Nothing here is needed for an
own instance; see the [README](../README.md) for that.

The source is the Forgejo repo `hkoeck/iDress` on the home network, which also has
the issues and milestones. GitHub is a push mirror of `main` and the tags: what
is changed there is overwritten by the next push.

## Production

One container on the homeserver behind Traefik and Authelia, with `/data` as
the only volume (SQLite, photos, VAPID key). A tag `X.Y.Z` makes Forgejo Actions
test, build and push the image to the Forgejo registry; the homeserver pins the
tag. The service itself (role `idress`, image pin, backups, secrets) lives in
the homeserver repos and is changed only through a ticket there
(`/issue-create homeserver`). Two constraints for that side: secrets go in via
`env_file`, because systemd `Environment=` splits JSON values; and a backup
must take a consistent SQLite dump, never a copy of the live file.

## Releases

CI and releases run on Forgejo Actions (runner: infra#471):

- every push to `main` or `renovate/**`: `ruff` and `pytest` (`.forgejo/workflows/ci.yml`)
- a tag `X.Y.Z`: tests, image build, push to
  `forgejo.home.int.hkoeck.com/hkoeck/idress:X.Y.Z` (`.forgejo/workflows/release.yml`)
- the same tag on GitHub, through the mirror: tests, image build, push to
  `ghcr.io/hkoeck/idress:X.Y.Z`, then a start of that image as the README describes
  it (`.github/workflows/release.yml`)
- a push to `preview`: tests, image build, push to `…/idress:preview` (see below)

To release: set `version` in `pyproject.toml` (and `uv lock`), add a `CHANGELOG.md` entry
and the in-app notes `whatsnew.X.Y.Z` in `static/i18n.js` (German and English; a test
checks them), set the image version in the README and `docs/setup.md`, commit,
then `git tag -a X.Y.Z -m "…" && git push origin X.Y.Z`. The workflow refuses a tag
that does not match the version in `pyproject.toml`. An existing tag can be
rebuilt by starting the release workflow by hand with that tag, on either side.

### Dependency updates

Every Monday, or when started by hand, Renovate (`.forgejo/workflows/renovate.yml`, rules in
`renovate.json`) opens or refreshes up to two pull requests: one with the packages named in
`pyproject.toml`, the Python image and uv, including changelogs, and one that refreshes
`uv.lock` for the packages those pull in. Renovate cannot combine the two. The tests run on
each branch and show on the pull request. Nothing is merged automatically, and a merged
update ships with the next normal release.

- Only releases that are at least 7 days old are taken (`minimumReleaseAge`, and
  `exclude-newer` in `pyproject.toml` for everything `uv lock` resolves).
- A new package in `pyproject.toml` needs a lower bound (`>=`), or Renovate skips it.
- The versions in `uses:` lines and of the Renovate image itself are changed by hand.

Two Actions secrets of this repo: `RENOVATE_TOKEN`, the token `server-renovate-idress` of the
Forgejo user `renovate`, who is a collaborator with write access here (scopes `write:repository`, `write:issue`, `read:user`,
`read:organization`), and `RENOVATE_GITHUB_COM_TOKEN`, a copy of the server's GitHub token
`server-renovate`, which has no permissions, for the changelogs. Where to renew them:
homeserver-infra, `docs/secrets-reference.md`.

### Preview

Web Push and the installed iPhone PWA need HTTPS, so they cannot be tested with
`run-dev.sh`. A push to the branch `preview` runs the tests, builds the image and
pushes it as `forgejo.home.int.hkoeck.com/hkoeck/idress:preview`
(`.forgejo/workflows/preview.yml`); a failing test publishes nothing. The
homeserver's preview instance (infra#482) picks up a new `:preview` within
about two minutes at `https://idress-preview.home.int.hkoeck.com`, with its own
data and `fake` for extraction and composition (never the production Gemini key).
Its profile menu offers "Produktionsdaten neu laden", which replaces the preview
data with a fresh copy of production (only with `IDRESS_SEED_REQUEST=1`, which
production never sets).

```bash
git push origin HEAD:preview            # current commit
git push --force origin <commit>:preview  # any commit, e.g. back to main
```

`preview` is a deploy branch without history of its own; releases still come
only from `X.Y.Z` tags.
