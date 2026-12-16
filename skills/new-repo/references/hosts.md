# Hosts and mirrors

The configured source of truth is `origin`, and nothing else is. Create the
repo there and push:

```bash
cd <repos>/<name>
D='<one-line description>'
<forge-cli> repo create <owner>/<name> --private -d "$D" --source . --push
```

(`--public` for a public repo; a Forgejo or Gitea CLI may also want
`--default-branch <branch>`.) Booleans in a Forgejo or Gitea API body go
through `--input -` as JSON, since `-f key=false` sends a string.

Then wire the mirror the config names. Whatever the mode, the mirror is
read-only for people: nobody pushes to it, and the forge holding a copy runs no
CI of its own unless the family says so (on Forgejo or Gitea,
`echo '{"has_actions": false}' | <cli> api -X PATCH repos/<o>/<name> --input -`,
with that host's CLI and owner).

### No mirror

Nothing to wire. Skip to the CI run below.

### Push mirror (the source of truth pushes to the mirror)

For a Forgejo or Gitea source of truth pushing to GitHub. Create the empty
mirror repo, then a server-side push mirror over SSH with a per-repo deploy
key, using the interval and key title from the config:

```bash
<mirror-cli> repo create <mirror-owner>/<name> --private -d "$D"
key=$(echo '{"remote_address":"ssh://git@github.com/<mirror-owner>/<name>.git","use_ssh":true,"interval":"<interval>","sync_on_commit":true}' \
  | <forge-cli> api -X POST repos/<owner>/<name>/push_mirrors --input - \
  | python3 -c 'import json,sys;print(json.load(sys.stdin)["public_key"])')
gh api -X POST repos/<mirror-owner>/<name>/keys -f title="<key title>" -f key="$key" -F read_only=false
<forge-cli> api -X POST repos/<owner>/<name>/push_mirrors-sync
```

The sync is asynchronous and can time out without starting. Poll until the
mirror's `<branch>` is the local HEAD, re-requesting the sync whenever
`last_error` is set or `last_update` does not move:

```bash
<forge-cli> api repos/<owner>/<name>/push_mirrors   # last_update, last_error
gh api repos/<mirror-owner>/<name>/commits/<branch> --jq .sha
```

A push mirror force-pushes every ref, so it deletes branches that exist only
on the mirror: use it only when nobody works on the mirror side.

### Pull mirror (the mirror fetches from the source of truth)

For a GitHub (or other) source of truth copied into a Forgejo or Gitea that
fetches on an interval. The mirror forge creates the repo itself, from the
interval in the config:

```bash
echo '{"clone_addr":"https://github.com/<owner>/<name>.git","repo_owner":"<mirror-owner>","repo_name":"<name>",
       "service":"git","mirror":true,"mirror_interval":"<interval>","private":true,"description":"..."}' \
  | <mirror-cli> api -X POST repos/migrate --input -
```

A private source needs a read-only credential in the body (`auth_username`,
`auth_token`): a fine-grained token limited to read access on the owner's
repositories, from wherever the config says it is kept. Treat it as a secret:

- Never print it or write it to the transcript. Read it from its file or store
  and pipe the JSON body straight into the API call.
- Test read access first with a credential helper and `git ls-remote`
  (output to `/dev/null`): a migrate that fails on authentication still leaves
  an empty, broken repo on the mirror forge, which has to be deleted before
  retrying.
- One token for every mirror of an owner keeps rotation to one place; note its
  expiry date where the config says, since the mirrors stop syncing when it
  lapses.

Check the mirror's `<branch>` against the source of truth once the migrate
returns (it clones synchronously):

```bash
<mirror-cli> api repos/<mirror-owner>/<name>/branches/<branch> --jq .commit.id
git rev-parse HEAD
```

### CI and the avatar

Watch the first CI run to green on every job, on the family's CI host
(`<ci-owner>` is the repo's owner there):

```bash
run=$(gh run list -R <ci-owner>/<name> --limit 1 --json databaseId --jq '.[0].databaseId')
gh run watch "$run" -R <ci-owner>/<name> --exit-status
```

Set the icon as the repo avatar on every Forgejo or Gitea host through its API
(the source of truth or the mirror), and by hand as the GitHub social preview
when the GitHub repo is public (`<cli>` and `<o>` are that host's CLI and
owner):

```bash
rsvg-convert -w 512 -h 512 icon.svg -o /tmp/<name>-avatar.png
printf '{"image":"%s"}' "$(base64 -w0 /tmp/<name>-avatar.png)" \
  | <cli> api -X POST repos/<o>/<name>/avatar --input -
```
