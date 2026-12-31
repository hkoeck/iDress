# Setup guide

From nothing to iDress on your iPhone. You need a computer or server that stays
on, with [podman](https://podman.io) or docker (the same options), x86-64.

## 1. Start it

```bash
curl -fL -o idress.env https://raw.githubusercontent.com/hkoeck/iDress/main/deploy/idress.env.example
```

Edit `idress.env`:

- `IDRESS_PERSONS`: the names of the people with a wardrobe, separated by commas
- `IDRESS_LAT` and `IDRESS_LON`: where you are, for the weather
- `IDRESS_PUBLIC_URL`: the address from step 4. Leave it for now.

```bash
podman run -d --name idress -p 127.0.0.1:8099:8099 -v idress-data:/data \
  --env-file idress.env --pull=always ghcr.io/hkoeck/idress:latest
```

Open `http://localhost:8099` on the same machine. `latest` is the newest release.
To choose yourself when to update, put a version from the
[changelog](../CHANGELOG.md) in its place, for example `idress:0.1.26`.

## 2. Enter the Gemini key

The app asks for it on first opening:

1. Create a key at [Google AI Studio](https://aistudio.google.com/apikey). It
   needs a Google account.
2. Paste it and tap **Test and save**. The app asks Google whether the key works
   and only then stores it.

To look around first, tap **Look at the demo first**. The demo needs no key.
You find the key again under your profile picture, in the settings: change it or
remove it there.

- The key lies in the data volume, readable only by the app, and is never shown
  again. Whoever reaches the app can replace it, which is one more reason for the
  login in step 4.
- You would rather keep it out of the app? Set `GEMINI_API_KEY` in `idress.env`.
  Then it counts instead, and the app cannot change it.
- Google gets the photos of your clothes and an outline of the day, see "Privacy"
  in [DESIGN.md](../DESIGN.md). What Google may do with them depends on your plan and
  country: [terms of the Gemini API](https://ai.google.dev/gemini-api/terms).
  Usage can cost money; AI Studio shows it.

## 3. Take the first photos

Open **Scan** and add photos, one garment each. The analysis runs in the
background. Check the result in the **Wardrobe**, then open **Today**. A look
needs at least a top, a bottom and shoes, and a jacket when it is cold.

## 4. Reach it from your iPhone

iDress has no login of its own, and the iPhone needs HTTPS to install the app and
to show notifications. So put something in front of it that does both.

**Only your own devices:** [Tailscale](https://tailscale.com) on the server and
the iPhone. It gives the server an HTTPS address that only your devices reach:

```bash
tailscale serve --bg 8099
```

**Through a domain:** a reverse proxy with a login, here
[Caddy](https://caddyserver.com) with [Authelia](https://www.authelia.com), both
on the same machine:

```
idress.example.org {
    forward_auth 127.0.0.1:9091 {
        uri /api/authz/forward-auth
        copy_headers Remote-User
    }
    reverse_proxy 127.0.0.1:8099
}
```

Then set `IDRESS_PUBLIC_URL` in `idress.env` to the new address and recreate the
container (step 5). Open the address in Safari, tap **Share**, then **Add to Home
Screen**. Switch on the morning notification in the installed app, in the settings
under your profile picture.

## 5. Update, or change `idress.env`

The data stays in the volume `idress-data`. Read the upgrade notes in the
[changelog](../CHANGELOG.md) first, then recreate the container. `--pull=always` in
the command fetches the newest version:

```bash
podman rm -f idress
podman run -d --name idress …   # the command from step 1
```

A backup of everything, photos and key included:

```bash
podman stop idress
podman volume export idress-data -o idress-backup.tar
podman start idress
```

## If something does not work

- `podman logs idress` shows what the app says.
- `http://localhost:8099/api/health` shows the version and, under `gemini_key`,
  where the key comes from: `app`, `env`, `missing`, or `unused` if Gemini is
  switched off.
