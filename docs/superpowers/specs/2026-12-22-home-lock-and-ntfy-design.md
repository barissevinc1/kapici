# Home-network lock and ntfy notifications: design

Date: 2026-12-22 · Status: draft, awaiting approval · Roadmap: week 5

## Intent

Kapıcı should tell the owner when a new device joins their home network, by a push
notification to their phone. The owner has no always-on machine at home and does not want to
run a server, so for now Kapıcı runs on their laptop, scanning on a schedule while the laptop
is on. Two things follow from that:

1. A laptop travels. A scheduled scan would detect and sweep whatever network it is on: a
   café, an office. That breaks the project's ethical-use rule ("only networks you own"), so
   scanning must be locked to the home network **before** notifications and the systemd timer
   arrive.
2. Notifications go through a server the owner does not run. The default is the public
   ntfy.sh, so the message itself must give away as little as possible.

## Goals

- Scans run only on the network Kapıcı has recorded as home. Anywhere else they stop before
  a single scan packet is sent.
- A push notification goes out when a scan finds a device that is not in the inventory.
- Works with the free ntfy.sh (no account) out of the box. Works unchanged with a
  self-hosted ntfy or a paid ntfy.sh plan by setting a server URL and a token.
- No device detail beyond IP and vendor leaves the machine unless the owner turns it on.
- A failed notification is not lost. It is retried on the next scan.
- Moving Kapıcı later to a Raspberry Pi needs no code change.

## Non-goals

- Running or bundling an ntfy server. Setting one up is documented, not automated.
- Fixing repeated NEW alerts from phones with private (rotating) MAC addresses. Marking
  devices as trusted or giving them names is a separate, later piece of work.
- The systemd timer itself (next roadmap item).
- Other channels (email, Telegram, …).

## Anti-goals: failures even if it technically works

- A scheduled scan sweeps a network that is not the owner's.
- A token or topic leaks: written to a world-readable file, printed in logs, or sent over
  plain HTTP.
- An alert flood: after a fresh install, after the laptop was off for days, or after a long
  run of failed sends.
- A broken or unreachable notification server makes the scan fail or lose inventory data.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| A | ntfy.sh only, minimal content | Simplest, but locks out self-hosting and paid plans later. |
| B | Self-hosted ntfy only, full content | Most private, but needs an always-on server, which the owner can't run. |
| **C** | **Any ntfy server, optional token, content level as an explicit setting** | Slightly more config. Starts on ntfy.sh today and moves to a VPS or paid plan by editing config. **Chosen.** |

An earlier idea, "a token means a private server, so send full detail", was dropped: paid
ntfy.sh plans also use tokens. The content level is its own setting.

For where Kapıcı runs: laptop now (chosen: no cost, enough for v0.1, accepted gap while it is
off), Raspberry Pi later if wanted.

## Part 1: home-network lock (first PR)

**What counts as home:** the router's identity, i.e. its IPv4 address **and** its MAC address,
together with the scanned network (e.g. `192.168.1.0/24`). The network address alone is not
enough: most home and café routers both use `192.168.1.0/24`.

**Recording home:** the first saved scan (the baseline scan) records the home network. The
CLI prints it plainly:

```
Home network saved: 192.168.1.0/24, router 192.168.1.1 (aa:bb:cc:dd:ee:ff).
Kapici will only scan this network from now on.
```

**Checking before every scan:**
1. Find the default route's gateway IP and interface (Scapy already returns the gateway in
   `scanner.detect_local_network`; today it is discarded).
2. Ask the gateway's MAC with one ARP request to the gateway only. This is the same request
   the operating system sends on any network anyway; it is not a sweep.
3. If the network, gateway IP or gateway MAC differs from home, stop before scanning, exit
   with a new non-zero code, and say why:
   ```
   Not on your home network (router 10.0.0.1 / 11:22:33:44:55:66), so nothing was scanned.
   If your router changed, run `kapici home forget` and scan again.
   ```

The lock applies to every scan, including `--no-save` and an explicit `--network`. The
`validate_target` private-range checks stay as they are, and the lock is an extra gate after them.

**Commands:**
- `kapici home`: show the recorded home network.
- `kapici home forget`: clear it (asks for confirmation; `--yes` skips). The next saved scan
  records home again. The inventory is kept.

**Storage:** schema v2 adds a single-row `home` table (network, gateway IP, gateway MAC,
recorded at). It uses the existing migration path, which backs up the database first.

**Edge cases:**
- Existing installs (inventory already present, no home row): the first scan after upgrading
  records home and prints the same message. It does not produce a new baseline.
- No default route or gateway does not answer: stop and say so. Do not scan.
- Router replaced: blocked, with the `home forget` hint above.

## Part 2: ntfy notifications (second PR)

**Config file:** `~/.config/kapici/config.toml` (respect `XDG_CONFIG_HOME`), created with mode
0600. Read with the standard library `tomllib`. Notifications are off when there is no
`[notify]` section, and Kapıcı then behaves exactly as today.

```toml
[notify]
server = "https://ntfy.sh"     # or your own server
topic  = "kapici-<random>"     # generated by `kapici notify init`
# token = "tk_..."              # optional; or set KAPICI_NTFY_TOKEN
detail = "minimal"              # "minimal" (IP + vendor) or "full" (+ hostname, MAC)
events = ["new"]                # any of "new", "back", "ip_changed"
```

**Security rules:**
- The server must be `https://`. Plain `http://` is refused unless `allow_http = true` is set.
  It is never allowed together with a token.
- If the file holds a token and is readable by group or others, Kapıcı refuses to use it and
  says how to fix it (`chmod 600 …`), the way `ssh` treats private keys.
- `KAPICI_NTFY_TOKEN` overrides the file's token. The token is never printed, logged or put
  in error messages.
- The topic counts as a secret too: `kapici notify init` generates it from `secrets` (at least
  20 random characters from `[a-z0-9]`). Kapıcı shows it only at init and in `notify test`
  output, never in scan output.

**Commands:**
- `kapici notify init`: write the `[notify]` section with a fresh random topic and print how
  to subscribe in the ntfy phone app. It refuses to overwrite an existing section.
- `kapici notify test`: send one test message with the current settings and report success or
  the exact failure (HTTP status, TLS, timeout).
- `kapici scan --no-notify`: skip notifications for this run.

**When notifications go out:** after `record_scan` commits, if notifications are on and the
scan was saved:
1. Take all events with `notified = 0`.
2. Keep those whose type is listed in `events` and send them in **one** message. List at most
   10 devices, then "and N more". If none are kept, send nothing.
3. On success, mark all the taken events `notified = 1`, including the filtered-out ones. That
   way, adding `"back"` later does not replay old history.
4. On failure, mark nothing and print one warning line to stderr. The scan still succeeds
   (exit 0) and the inventory is saved. The next scan retries.

The baseline scan creates no events, so it sends nothing. `--no-save` creates no events either.

**Message (English, like the CLI):**

| detail | Title | Body (one line per device) |
|---|---|---|
| minimal | `New device on your network` | `192.168.1.23 Apple` / `192.168.1.40 (random MAC)` |
| full | same | `192.168.1.23 Apple iphone-of-x aa:bb:cc:dd:ee:ff` |

For other event types the title becomes "Device back" or "IP changed", and a mixed batch uses
"Network changes". Device names have already been sanitised by PR 4.

**Sending:** HTTP POST with the standard library (`urllib.request`); no new dependency. Headers
`Title`, `Tags`, optional `Authorization: Bearer …`. 10 second timeout. No retry loop inside a
scan, because the next scan is the retry.

## Rollback

- **Part 1:** the migration backs up the database before going to schema v2. Older Kapıcı
  refuses a v2 database, so rolling back the code means restoring that backup file. This is
  documented in the PR.
- **Part 2:** no schema change. Removing the `[notify]` section, or running with
  `--no-notify`, turns the feature off completely. Reverting the PR's merge commit removes it.

## Docs

- `docs/notifications.md` + `docs/tr/bildirimler.md`: ntfy.sh quick start; why the topic is a
  secret; detail levels; moving to a self-hosted server or paid plan (deny-all, write-only
  token, iOS `upstream-base-url`).
- README.md + README.tr.md: feature list and a short "notifications" section.
- `docs/ethical-use.md` + Turkish: mention the home-network lock.

## Testing

- No real network or HTTP in tests: inject the gateway lookup and the HTTP sender.
- Lock: first scan records home; same network passes; different gateway MAC, different
  gateway IP or different network blocks before any scan; `home forget`; upgrade from a v1
  database with inventory.
- Notify: config parsing and validation (http refused, token with loose permissions refused,
  env override); batching and the 10-device cap; minimal vs full content; filtered events
  marked; failure leaves events pending and the scan still exits 0; baseline sends nothing;
  the token never appears in output.

## Left to the builder

- Exact exit code numbers, module names and wording of help texts.
- `Tags` / priority values in the ntfy message.
- How `notify init` merges into an existing config file that has other sections (today there
  are none).
