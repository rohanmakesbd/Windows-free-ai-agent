# Adding an API key and running a live test

This guide is for **you**, on **your** machine. The project never asks an agent, a reviewer, or
a repository maintainer for a key, and no key belongs in this repository, in a chat, in a
GitHub issue, or in an `.env` file.

## Where a key can live

| Location | Allowed? | Notes |
|---|---|---|
| Inside the app, API Manager page | **Yes** | Written to the OS credential vault (Windows Credential Manager) |
| `.env` file | **No** | The app does not read it; it is excluded from the handoff ZIP |
| Source code, docs, screenshots | **No** | `scripts/secret_scan.py` fails the release if it detects one |
| Chat, issue tracker, email | **No** | Treat any leaked key as compromised and rotate it |

## Steps (5 minutes)

1. Create a key in the provider's own console:
   - Groq — <https://console.groq.com/keys>
   - OpenRouter — <https://openrouter.ai/keys>
   - Cerebras — <https://cloud.cerebras.ai/>
   Review that provider's current terms, free-tier limits, and billing before use. This project
   does not promise free availability and never configures billing.
2. Open **Provider API Manager** in the app. The page shows the active credential vault, e.g.
   `WinVaultKeyring (keyring.backends.Windows) — secure`. If it does not say *secure* plus
   *Windows*, stop: the app refuses to store keys on an unsupported backend.
3. Choose the provider, click **Add / replace API key**, paste the key into the masked field.
   The key is not echoed, logged, or written to SQLite.
4. Click **Test connection**. This calls the provider's model-list endpoint only.
   - Success: the page lists models. Choose one on the **Models** page and *Set selected default*.
   - HTTP 401: the key is wrong or expired.
   - HTTP 429: rate limited; wait for the interval the message states.
   - Timeout: check network, proxy, and VPN.
5. Go to **AI Chat**, send one short, non-sensitive message (for example `Hello, what can you do?`).
   Confirm the reply appears and the status line names the provider.
6. Check the usage panel: provider-reported tokens and the rough local estimate are kept apart.
7. Never paste key material into **Plan local actions** prompts; plans are sent to the provider.

## Recording the result

Add a row to the evidence table in `docs/WINDOWS_TESTING.md`:

| Check | Environment/build | Mock or real | Result | Notes |
|---|---|---|---|---|
| Provider request | Windows 11, app 0.1.0-rc1 | real, key held locally | Pass/Fail | provider/model, date, error status |

Do **not** write the key itself, a fragment of it, or its length.

## Removing a key

API Manager → select provider → **Remove API key**. The entry is deleted from the vault. Also
revoke it in the provider console if it was ever exposed.

## What the automated tests do and do not do

- Offline tests use fake transports. They prove the request shape, error mapping, and retry
  rules. They do **not** prove your key works.
- `scripts/windows_doctor.py` reports only whether a key is *present* (`live_api: SKIP`); it
  never performs a live request.
- A live test is manual by design: it spends your quota and sends your text to a third party.
- If you cannot test live, record the item as **Pending — live API not tested**. Never mark it
  passed on the strength of offline tests.
