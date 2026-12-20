# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `kapici scan`: ARP scan of the local network, with automatic network detection.
- Safety boundary: only private (RFC 1918) IPv4 networks, at most /24 unless `--allow-large` (hard limit /16).
- Project skeleton: package layout, `kapici version` command, tests, CI.
- Documentation in English and Turkish.
- Dev container for GitHub Codespaces (Python 3.12, ruff, mypy, pytest).
