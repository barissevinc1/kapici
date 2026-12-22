# Windows support: design

Date: 2026-12-22 · Status: approved in conversation · Branch: `feat/windows`, stacked on `feat/home-lock` (PR #6)

## Intent

The owner's laptop runs Windows, and that laptop is where Kapıcı will live. Today Kapıcı is
written for Linux only: `sudo`, `CAP_NET_RAW`, XDG paths, POSIX file modes, and a planned
systemd timer. This change makes Windows a fully supported platform next to Linux. Linux
support stays, for a Raspberry Pi later and for other users. It also makes the owner's
"test locally, then merge" rule possible for PR #6, because the owner can only test on Windows.

## Goals

- `kapici scan`, `kapici devices`, `kapici home` and `kapici home forget` work on Windows 10/11
  with Python 3.12+ and Npcap, against the real home network.
- The home-network lock (PR #6) works the same way on Windows, including the check that the
  scan interface matches the interface the router answered on.
- Data lives in the user's own profile, and errors tell a Windows user exactly what to do (install
  Npcap, or run as administrator).
- CI runs the test suite on Windows as well as Linux.
- Docs explain the Windows setup in English and Turkish.

## Non-goals

- Scheduled scans. Windows Task Scheduler and the systemd timer are both done in the timer
  week (roadmap week 7).
- An installer, `.exe` or Microsoft Store package. Kapıcı is installed with pip, as on Linux.
- Bundling or auto-installing Npcap. Its free licence does not allow redistribution, so the owner
  installs it.
- Setting Windows ACLs explicitly. The user profile's default ACLs are relied on (see Data and
  permissions).
- macOS.

## Anti-goals

- The Windows code path weakens the home-network lock, for example by an interface-name
  mismatch that lets a scan pass on the wrong adapter.
- Two diverging scan implementations to maintain.
- A crash with a traceback when Npcap is missing or rights are insufficient.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A** | **Scapy + Npcap**: the same scan code as Linux | One code path for the security-critical scan and lock. The user installs the Npcap driver (widely used; Nmap/Wireshark). **Chosen.** |
| B | Windows `SendARP` (iphlpapi via `ctypes`) | No driver and no admin rights, but a second scan and probe implementation, slower sweeps, and double the testing. |
| — | WSL | Rejected: WSL's NAT'd network usually cannot see the home LAN; mirrored mode is not reliable for raw ARP. |

## Design

**Scanning and the gateway probe**
- No new scan code. `scanner.detect_local_network`, `probe_gateway` and `arp_scan` keep using
  Scapy, which uses Npcap on Windows.
- Interface names: on Windows, Scapy has several names per adapter (friendly name such as
  `Wi-Fi`, and an NPF device name). Every interface comparison resolves both sides to Scapy's
  interface object first (`scapy.interfaces.resolve_iface`): `pick_local_network`'s route
  matching and the CLI's `--interface` vs `gateway.iface` check. A user may pass `--interface
  Wi-Fi`.
- Missing Npcap: Scapy then has no layer-2 socket and raises on send. That error (and
  `PermissionError` / `OSError` from Npcap's admin-only mode) becomes `ScanPermissionError`
  with a platform-specific message:
  - Linux (unchanged): `ARP scanning needs raw socket access. Run with sudo, or grant only CAP_NET_RAW …`
  - Windows: `ARP scanning on Windows needs Npcap (https://npcap.com). Install it, then run Kapici again; if Npcap was installed in admin-only mode, use a terminal opened with "Run as administrator".`
  The builder must check what Scapy actually raises without Npcap and map exactly that.

**Data and permissions**
- Default database path: Windows `%LOCALAPPDATA%\kapici\kapici.db`. Linux keeps
  `$XDG_DATA_HOME/kapici/kapici.db`. `--db` help text names both.
- POSIX modes (`0600` / `0700`) are still applied on Linux. On Windows, `chmod` only toggles
  read-only, so Kapıcı does not rely on it. Privacy comes from `%LOCALAPPDATA%`, which is
  inside the user profile and by default readable only by that user, SYSTEM and Administrators.
  The docs say this plainly.
- Upcoming ntfy work (Part 2 of `2026-12-22-home-lock-and-ntfy-design.md`): the config file
  goes to `%APPDATA%\kapici\config.toml` on Windows. The "token in a file readable by others"
  refusal is POSIX-only. On Windows it is skipped, and the docs recommend `KAPICI_NTFY_TOKEN`
  for the token. That plan is amended accordingly when it is executed.

**Console output**
- Hostnames can contain characters the Windows console code page cannot encode when output is
  redirected to a file. Printing must never crash: stdout and stderr use `errors="replace"`
  (`sys.stdout.reconfigure`) at CLI start.

**Packaging and CI**
- `pyproject.toml`: add the classifier `Operating System :: Microsoft :: Windows`.
- CI: matrix `os: [ubuntu-latest, windows-latest]` × Python 3.12 / 3.13. The tests already fake
  Scapy's network calls, so CI needs no Npcap. Tests that assert POSIX modes are skipped on
  Windows with a reason, and Windows-only tests (default path under `LOCALAPPDATA`, the
  Windows permission message) are skipped elsewhere. Platform is decided through one small
  helper (`kapici.platform.is_windows()`), so tests can fake it on Linux too.

**Docs (EN + TR)**
- `docs/windows.md` + `docs/tr/windows.md`, covering:
  - installing Python 3.12+ ("Add to PATH")
  - installing Npcap (WinPcap compatibility mode off; admin-only mode is the owner's choice, with
    what each means)
  - `py -m venv .venv`, `.venv\Scripts\pip install -e .`, `.venv\Scripts\kapici scan`
  - where the data lives
  - testing the home lock (for example on a phone hotspot)
- README (EN/TR): Windows as a supported platform, linking the guide.

## Rollback

There is no schema change. Reverting the merge commit removes Windows support, and Linux
behaviour is unchanged by design (its paths, modes and messages stay the same). Linux tests
must pass unchanged.

## Testing

- Unit tests (both OSes in CI):
  - default path per platform
  - permission message per platform
  - Npcap-missing error mapped to `ScanPermissionError`
  - interface comparison by resolved interface (friendly name vs device name of the same adapter
    passes; a different adapter is refused)
  - output with an unencodable hostname does not crash
- Manual, by the owner on the Windows laptop on the real home network:
  1. first scan records home
  2. second scan passes
  3. `kapici home`
  4. on a phone hotspot the scan stops with exit 5

  This manual check also covers PR #6.

## Left to the builder

- The exact exception Scapy raises without Npcap, and how to recognise it robustly.
- Whether `resolve_iface` needs a fallback when an interface name is unknown (an unknown name
  must be refused, never passed through).
- Wording of help texts, and where the platform helper lives.
