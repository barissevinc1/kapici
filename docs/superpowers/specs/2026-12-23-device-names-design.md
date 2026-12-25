# Device names: design

Date: 2026-12-23 · Status: design approved in conversation, document awaiting approval

## Intent

The owner should see at a glance which device belongs to whom, and so notice the one they do not
recognise. Today the lists show an IP address, a MAC address and at best a manufacturer; phones
often show only `(random MAC)`.

## Goals

- Give a known device a name, change it, and remove it, from the command line.
- Show the name first in `kapici scan` and `kapici devices`.
- Keep names on the computer unless the owner has chosen detailed notifications.

## Non-goals

- Marking devices as trusted. The `trusted` column stays unused.
- Recognising a phone after its random MAC address has changed.
- Naming devices that are not in the inventory yet.
- A wizard, importing names, and a Turkish interface (separate roadmap items).

## Anti-goals

- A name silences an alert, or changes which events are raised.
- Kapıcı guesses which device was meant.
- A name reaches the ntfy server with the default settings.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A** | **`kapici name set` and `name remove`, stored in the inventory** | The device can be picked by IP address. The column already exists. **Chosen.** |
| B | Names in `config.toml` | Easy to edit in bulk, but the owner has to copy MAC addresses by hand. |
| C | A wizard that asks about each unnamed device | Pleasant for a first run, but more to build and test. Can be added on top of A later. |

## Commands

```text
kapici name set DEVICE NAME [--db PATH]
kapici name remove DEVICE [--db PATH]
```

**DEVICE** is one of:

- a MAC address, in upper or lower case, with `:` or `-`;
- the last known IP address;
- the current name, ignoring upper and lower case.

If nothing matches, the command says so and points to `kapici devices`. If several devices match,
it changes nothing, lists them (MAC address, IP address, description, last seen) and asks for the
MAC address. Two devices can share a last known IP address, because routers hand addresses out
again.

**NAME** is 1 to 40 characters after trimming spaces at both ends. Letters of any language, spaces
and simple emoji are fine. Refused, with a reason: control and other unprintable characters, and
anything that reads as an IP or MAC address, because it could not be told apart from one.

Several devices may have the same name. This is the answer to a phone whose random address has
changed: give the new entry the same name.

**Output.** `set` prints the name, MAC address, IP address, description and last-seen time of the
device, so that a wrong pick is noticed, and the old name if it replaced one. `remove` prints which
name was removed from which device; removing from a device without a name says so and succeeds.

**Exit codes.** 0 on success; 2 for no match, several matches or an unusable name; 4 when the
inventory cannot be opened. A missing inventory is not created: the command says to run
`kapici scan` first and exits 2.

## Where names appear

- **`kapici scan` and `kapici devices`:** first in the DEVICE column, followed by manufacturer and
  hostname as today. `scan --no-save` also shows names if there is an inventory; it only reads it.
- **Notifications:** first in the device line with `detail = "full"`. With `"minimal"`, the
  default, the message stays exactly as it is now.
- **Never:** the scheduled-scan log, its state file and the "scanning has stopped" alert.

By default only new devices are notified, and a new device has no name yet. So names in
notifications matter only to people who also turn on `"back"` or `"ip_changed"`.

## Linux

The names live in the inventory of the user who runs the command. Someone who scans with `sudo`
uses `sudo` here too. Someone with scheduled scans uses their own account. The guide says so.

## Safety and rollback

- Names are personal data. They are kept in the inventory, which already has owner-only
  permissions on Linux and profile permissions on Windows.
- The change is one SQL update with bound values. Nothing else in the inventory is touched.
- There is no schema change: the `alias` column has existed since version 1.
- Rollback: revert the merge commit. Names stay in the database, and older versions already show
  them in `kapici devices`.

## Docs (EN + TR)

A short section on names in the README pages; the `detail` setting and the "names stay on your
computer" sentence in the notification guides; a line in the ethical-use guides about naming devices
after people; the changelog.

## Testing

- Picking a device: each MAC format, IP address, name in another case, no match, several matches
  (nothing is changed).
- Names: Turkish letters, exactly 40 and 41 characters, only spaces, a control character, something
  that looks like an IP or MAC address.
- A name survives later scans, and a named device still raises the same events.
- `scan`, `scan --no-save` and `devices` show it. `minimal` messages do not contain it; `full`
  ones do.
- A missing or unreadable inventory gives a clean message.
- By the owner on Windows, before merging: name a device by IP address with a Turkish name, see it
  in both lists, give a second device the same name, and remove one.

## Left to the builder

- Module layout, exact wording, and how names are compared when ignoring case.
