<!-- markdownlint-disable MD033 MD041 -->
<p align="center">
  <img src="assets/img/printjobhistoryextended.svg" alt="OctoPrint‑PrintJobHistoryExtended icon" width="96" />
</p>
<h1 align="center">OctoPrint‑PrintJobHistoryExtended</h1>
<!-- markdownlint-enable MD033 MD041 -->

[![License](https://img.shields.io/github/license/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=gnu&logoColor=white)](LICENSE.txt)
[![Python](https://img.shields.io/badge/python-3.9--3.15-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org)
[![OctoPrint](https://img.shields.io/badge/OctoPrint-2.0.0%2B-blue?style=flat-square&logo=octoprint&logoColor=white)](https://octoprint.org)
[![Release](https://img.shields.io/github/v/release/Ajimaru/OctoPrint-PrintJobHistoryExtended?sort=semver&style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/releases/latest)
[![Pre-release](https://img.shields.io/github/v/release/Ajimaru/OctoPrint-PrintJobHistoryExtended?include_prereleases&sort=semver&label=pre-release&style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/releases)
[![Downloads](https://img.shields.io/github/downloads/Ajimaru/OctoPrint-PrintJobHistoryExtended/total?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/releases)
[![Made with Love](https://img.shields.io/badge/made_with-%E2%9D%A4%EF%B8%8F-ff69b4?style=flat-square)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended)

**Records every print job with result, duration, temperatures, filament, cost and an image.**\
**Browse, edit, compare and report your print history, stored in SQLite or MySQL/MariaDB.**

<!-- markdownlint-disable MD033 -->
<p align="center">
  <img src="assets/img/print-job-table.png" width="588" alt="Print job table with filament use, notes, costs and images">
  <br>
  <em>Print job table – every print with filament, costs and an image</em>
</p>

<br>

<p align="center">
  <img src="assets/img/edit-print-job-costs.png" width="640" alt="Edit dialog of a print job showing its cost breakdown">
  <br>
  <em>Edit dialog – costs, note and image of a single print job</em>
</p>

<!-- markdownlint-enable MD033 -->

## Highlights

- 📋 **Every print recorded** – result, times, temperatures, layers, file and a note
- 🧵 **Filament and spools** – usage and material cost from Spool Manager Extended
- 💶 **Cost breakdown** – filament, measured electricity (Tasmota), printer wear and extras
- 🖼️ **Image per job** – slicer preview or webcam snapshot, upload your own
- ⚖️ **Compare slicer settings** – side by side for two or more jobs
- 📅 **Print calendar** – month and year view of what was printed and how it went
- 📊 **Statistics, reports and CSV** – totals per filter, printable reports, export and import
- 🗄️ **SQLite or MySQL/MariaDB** – shared database for several OctoPrint instances

## About this fork

Forked from [vojtakaniok/OctoPrint-PrintJobHistory](https://github.com/vojtakaniok/OctoPrint-PrintJobHistory),\
based on the original [OctoPrint-PrintJobHistory](https://github.com/OllisGit/OctoPrint-PrintJobHistory) by **OllisGit**.

> [!NOTE]
> I maintain this fork for my own printer setup with the help of
> AI, and if it helps others, even better. I have tested my changes to the best of my
> knowledge and ability; every change runs through an automated test suite, CI and security scanning
> (CodeQL, secret scanning). Disclosed here per the OctoPrint plugin guidelines. Issues
> and discussions are welcome.

## Installation

> [!CAUTION]
> This is a personal project, in an early development stage,
> and I make no guarantees about its functionality or safety.
> It has not been fully tested and should not be used in production environments.
> **Use at your own risk.**

> [!WARNING]
> Back up OctoPrint before installing. Coming from PrintJobHistory? Read the
> [migration notes](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/wiki/User-Guide#migrating-from-printjobhistory) first.

In OctoPrint, open **Settings → Plugin Manager → Get More…**, paste this URL
under **… from URL**, click **Install** and restart OctoPrint:

```text
https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/archive/refs/heads/main.zip
```

The link installs the newest release from the `main` branch, for now a beta. Updates
arrive through OctoPrint's Software Update; to be offered further betas, select its
**Pre-release** channel there. All versions are on the
[releases page](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/releases).

## Documentation

Configuration, usage and development notes live in the **[wiki](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/wiki)**:

- [Configuration](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/wiki/Configuration) – recording, costs, camera, reports, storage and permissions
- [User Guide](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/wiki/User-Guide) – table, calendar, edit dialog, statistics, compare, reports and migration
- [Development Guide](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/wiki/Development-Guide) – architecture, hooks, REST API and code reference

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).

## License

AGPL-3.0 – see [LICENSE.txt](LICENSE.txt). The bundled JavaScript libraries (Quill, Day.js,
jQuery DateTimePicker) keep their own licenses – see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Support

- 🐛 [Issues](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/issues) – bug reports and feature requests
- 💬 [Discussions](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/discussions) – questions, ideas and show-and-tell

## 100% Badge Coverage

Every status and quality badge of this project, grouped by topic.

<!-- markdownlint-disable MD033 -->
<details>
<summary>Show all badges</summary>

### 🏗️ Build & Test

[![CI](https://img.shields.io/github/actions/workflow/status/Ajimaru/OctoPrint-PrintJobHistoryExtended/ci.yml?branch=main&style=flat-square&label=CI&logo=githubactions&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/actions/workflows/ci.yml?query=branch%3Amain)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/Ajimaru/OctoPrint-PrintJobHistoryExtended/codeql.yml?branch=main&style=flat-square&label=CodeQL&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/actions/workflows/codeql.yml?query=branch%3Amain)
[![Release](https://img.shields.io/github/actions/workflow/status/Ajimaru/OctoPrint-PrintJobHistoryExtended/release.yaml?style=flat-square&label=release&logo=githubactions&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/actions/workflows/release.yaml)
[![Wiki sync](https://img.shields.io/github/actions/workflow/status/Ajimaru/OctoPrint-PrintJobHistoryExtended/wiki-sync.yml?branch=main&style=flat-square&label=wiki&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/actions/workflows/wiki-sync.yml?query=branch%3Amain)

### 🧪 Code Quality

[![Code style: Ruff](https://img.shields.io/badge/code%20style-ruff-261230?style=flat-square&logo=ruff&logoColor=D7FF64)](https://github.com/astral-sh/ruff)
[![Imports: isort](https://img.shields.io/badge/%20imports-isort-%231674b1?style=flat-square&labelColor=ef8336&logo=python&logoColor=white)](https://pycqa.github.io/isort/)
[![Code style: prettier](https://img.shields.io/badge/code_style-prettier-ff69b4?style=flat-square&logo=prettier&logoColor=white)](https://github.com/prettier/prettier)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?style=flat-square&logo=pre-commit&logoColor=white)](https://pre-commit.com/)
[![Codacy](https://img.shields.io/codacy/grade/d655a51b46c24d83a8be12614bb2123e/main?style=flat-square&logo=codacy&logoColor=white)](https://app.codacy.com/gh/Ajimaru/OctoPrint-PrintJobHistoryExtended/dashboard?branch=main)
[![Coverage](https://img.shields.io/codecov/c/github/Ajimaru/OctoPrint-PrintJobHistoryExtended/main?style=flat-square&logo=codecov&logoColor=white)](https://app.codecov.io/gh/Ajimaru/OctoPrint-PrintJobHistoryExtended/tree/main)

### 🔄 Release

[![Versioning: PEP 440](https://img.shields.io/badge/versioning-PEP%20440-blue?style=flat-square&logo=python&logoColor=white)](https://peps.python.org/pep-0440/)
[![Release date](https://img.shields.io/github/release-date/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/releases)
[![Maintenance](https://img.shields.io/maintenance/yes/2026?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/graphs/commit-activity)

### 📊 Activity

[![Open issues](https://img.shields.io/github/issues/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/issues?q=is%3Aissue%20state%3Aopen)
[![Closed issues](https://img.shields.io/github/issues-closed-raw/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/issues?q=is%3Aissue%20state%3Aclosed)
[![Open PRs](https://img.shields.io/github/issues-pr/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/pulls?q=is%3Apr%20is%3Aopen)
[![Closed PRs](https://img.shields.io/github/issues-pr-closed/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/pulls?q=is%3Apr%20is%3Aclosed)
[![Last commit](https://img.shields.io/github/last-commit/Ajimaru/OctoPrint-PrintJobHistoryExtended/main?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/commits/main)
[![Commit activity](https://img.shields.io/github/commit-activity/y/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/graphs/commit-activity)
[![Contributors](https://img.shields.io/github/contributors/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/graphs/contributors)

### 🧾 Metadata

![Code size](https://img.shields.io/github/languages/code-size/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)
[![Security policy](https://img.shields.io/badge/security-policy-blue?style=flat-square&logo=github&logoColor=white)](SECURITY.md)
![Languages](https://img.shields.io/github/languages/count/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)
![Top language](https://img.shields.io/github/languages/top/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=flat-square&logo=github&logoColor=white)

</details>
<!-- markdownlint-enable MD033 -->

---

![Stars](https://img.shields.io/github/stars/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=social&logo=github)
![Forks](https://img.shields.io/github/forks/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=social&logo=github)
![Watchers](https://img.shields.io/github/watchers/Ajimaru/OctoPrint-PrintJobHistoryExtended?style=social&logo=github)

**Like this plugin?** ⭐ Star the repo and share it with the OctoPrint community!
