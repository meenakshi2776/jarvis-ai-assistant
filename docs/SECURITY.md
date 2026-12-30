# Security and privacy

Report a vulnerability through GitHub's private vulnerability reporting, not a public issue.

## Protections

- **Passwords** are hashed with Argon2id. Sign-in is rate limited by address and account, and takes equally long
  for unknown emails.
- **Sessions.** Access tokens last 15 minutes and are checked against the session, so signing out or disabling an
  account works at once. Refresh tokens are stored as hashes and work once. Reusing an old one ends the session.
  Browsers hold them in an `HttpOnly`, `SameSite=Strict` cookie, phones in the system keystore, and Windows in
  Credential Manager.
- **Isolation.** Every query is limited to the signed-in account. Other people's records look the same as missing
  ones. `tests/test_isolation.py` tries every type of record by ID, by list and through the assistant.
- **Tools.** The model can only request registered tools. Arguments are validated, and deleting, sending and
  calendar changes need the person's approval, which works once and expires after 24 hours.
- **Google.** Passwords are never requested. The connection is completed by the signed-in page, so a link from one
  account cannot attach another person's Google account. Tokens are encrypted and revoked on disconnect.
- **Web pages** fetched for a person cannot reach private networks. The checked address is the one connected to, and
  redirects are checked again.
- **Uploads** are limited in size and total, identified by content, and downloaded only as attachments. Photos are
  decoded and saved again, which removes location and camera details.
- **Browser.** A strict content security policy, no framing, no referrer. Answers cannot load images or run scripts.
- **Logs.** Error logs hold the type and place of an error, not its message. The administrator pages show counts and
  account status only.

## Known limits

- Text in web pages, documents, photos and email can try to manipulate a language model. The model is told to treat it as
  information, and approval protects the actions that delete, send or change a calendar. Reading a web page or saving
  a memory does not need approval, so a hostile page could cause an unwanted lookup or memory. Check saved memories in
  Settings.
- Data is not end-to-end encrypted. Whoever runs the server can read its database, and messages go to the configured AI
  provider.
- Without an email provider, addresses are not verified.
- There is no second sign-in factor.
- There has been no independent security audit.

## Personal data

`/privacy` explains to users what is stored and who receives it. In Settings, Account, people can download their data
and delete their account, which removes every record at once. Backups follow the database host's retention period.
