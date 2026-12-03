# Security Policy

## Supported versions

Security fixes are provided for the latest released version. Please make sure
you are running the most recent release before reporting an issue.

## Security model

How PrintJobHistoryExtended handles the print history and credentials:

- **Permissions.** Reading the history needs the plugin's *View* permission (or
  one of its write permissions); editing and deleting jobs need *Edit job* and
  *Delete job* (admins and users by default). CSV import, the database export
  and testing a database connection need OctoPrint's *Settings* permission.
- **Credentials.** The external database password is an admin-only setting
  that OctoPrint does not send to other users.
- **Storage.** Jobs live in a local SQLite database by default; MySQL and
  PostgreSQL use the connection data from the settings. Snapshots are taken
  through OctoPrint's snapshot webcam and stored in the plugin's data folder.

## Reporting a vulnerability

**Please do not open a public GitHub issue for security vulnerabilities.**

Report it privately through GitHub's
[private vulnerability reporting](https://github.com/Ajimaru/OctoPrint-PrintJobHistoryExtended/security/advisories/new)
or by email to **ajimaru_gdr [at] pm [dot] me**. Include:

- A description of the vulnerability and its potential impact.
- Steps to reproduce or a proof-of-concept (if safe to share).
- Any suggested mitigations you are aware of.

You will receive an acknowledgement of your report, followed by a status update
once it has been reviewed. If the issue is confirmed, a patch and coordinated
disclosure will follow as quickly as possible.

## Scope

Issues in scope for this project:

- Authentication or authorization bypasses in the plugin's API endpoints.
- Disclosure of the database password to non-admin users.
- Arbitrary file read/write via imports, exports, snapshots or settings.
- SQL or script injection through job data or CSV imports.

Out of scope:

- Vulnerabilities in OctoPrint itself — please report those to the
  [OctoPrint project](https://github.com/OctoPrint/OctoPrint/security).
- Issues that require physical access to the OctoPrint host.
