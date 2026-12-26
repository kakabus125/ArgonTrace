# Security and privacy

Use public wallet identifiers only. ArgonTrace never needs a wallet recovery phrase, signing key, exchange password or funds. Use read-only provider credentials. Treat any API endpoint you configure as a recipient of your queries.

- Keep your local profile, payment records, exports, logs and `.env` out of Git. A local configuration file may contain plain text secrets.
- Use only a redacted description when reporting a bug. Do not upload client addresses, order details, request URLs with credentials or raw reports.
- Revoke a leaked API credential at the provider before trying to remove copies.
- Verify the source of a download and the release checksum before running an executable. A checksum only helps when obtained from a trusted location.
- Share sensitive reports privately with the repository owner. If available, use **Security → Report a vulnerability**. If the private channel is unavailable, ask the maintainer to enable it without including sensitive details in a public issue.
