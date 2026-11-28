# Connect GitHub to Orbit

Orbit can read repositories, issues, pull requests and small repository text files in the workspace and by browser voice. This connection cannot create issues, comment, merge, push or delete anything. It does not enable outbound phone notifications.

## 1. Register a GitHub App

Open [GitHub → Settings → Developer settings → GitHub Apps → New GitHub App](https://github.com/settings/apps/new). Use a unique name such as `Orbit YourName`.

- Homepage URL: `http://127.0.0.1:8001`
- Callback URL: **`http://127.0.0.1:8001/api/v1/github/oauth/callback`**
- Keep **Expire user authorization tokens** enabled.
- Leave **Request user authorization (OAuth) during installation** disabled; Orbit starts authorization from Connections after installation.
- Leave **Enable Device Flow** disabled and **Webhook → Active** unchecked. No webhook URL or private key is needed for this user authorization flow.
- Repository permissions: **Contents → Read-only**, **Issues → Read-only**, **Pull requests → Read-only**. Metadata read access is automatic. Leave account and organization permissions unset.
- For a personal setup, choose **Only on this account** under where the App can be installed. Select a broader installation option only if you need other accounts/organizations.

Use the same hostname throughout sign-in: `127.0.0.1` and `localhost` are different browser cookie hosts. If you change the API port or deploy Orbit, register the exact new callback on GitHub and in `.env`. Non-local callbacks must use HTTPS.

## 2. Add the App credentials

On the App's settings page, copy its **Client ID** (not App ID), generate a **client secret**, and find its URL slug. For `https://github.com/apps/orbit-yourname`, the slug is `orbit-yourname`.

Add to `backend/.env`:

```dotenv
GITHUB_CLIENT_ID=your_app_client_id
GITHUB_CLIENT_SECRET=your_app_client_secret
GITHUB_APP_SLUG=orbit-yourname
GITHUB_OAUTH_REDIRECT_URI=http://127.0.0.1:8001/api/v1/github/oauth/callback
GITHUB_STATE_DB=var/github/connection.sqlite3
```

Keep these values on the backend. Do not add them to frontend environment variables or commit `.env`. A GitHub App user token is used, rather than a broad `repo` OAuth scope or your CLI credentials.

## 3. Install and connect

1. On GitHub, open the App's **Install App** page, select your account, and select the repositories Orbit should access. An organization may require owner approval.
2. Restart the API and voice worker after adding the settings. From `backend`, using your existing virtual environment:

   ```sh
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8001
   ```

   In a separate terminal:

   ```sh
   .venv/bin/python -m voice.agent dev
   ```

   Stop any previous instance of each process before replacing it.
3. Open **Orbit → Workspace → Connections → GitHub → Connect GitHub**. Sign in and authorize the App, then follow **Return to Orbit connections**.
4. Select an account if there are multiple installations. Choose a repository to browse open issues and pull requests; select an item to read its description. **Choose repositories** opens GitHub's installation settings.
5. End and restart an existing browser voice connection so the worker loads the new GitHub tools.

Try: “Show my GitHub repositories”, “What open issues are in owner/repository?”, “Read pull request number 12 in owner/repository”, or “Read its README.md”. Results appear in Orbit Activity alongside the globe and remain in eligible saved sessions. Listings are paginated; ask for the next page when needed. File and description reads are bounded; use the GitHub link for full content. Comments, diffs and code execution are outside this integration.

For “Is there a repo named practic?”, Orbit uses repository discovery across the
App's selected accounts and repository pages. It ranks exact names first, then
partial names, similar spellings (such as `practice-project`) and description
keywords. Results retain real names and include match labels in Orbit Activity.
It describes an approximate match as a candidate and asks when the intended repo
is ambiguous. An explicit owner restriction stays in force. Discovery is bounded
to 20 list requests and a 12-second scan window; a slow in-flight request can finish
after that window. If coverage is incomplete, Orbit reports that and asks for an
account/owner restriction rather than claiming a repository does not exist.
Matching runs locally without extra embedding, LLM or paid search requests.

## Storage and troubleshooting

Credentials and refresh tokens are encrypted in `backend/var/github/connection.sqlite3`. Its adjacent `connection.key` is required to decrypt them; both stay backend-only with private file permissions. Back up or remove them together. Refresh happens on demand and is serialized across API/worker processes. Existing Google, STT, LLM, TTS and phone configuration is unchanged.

**Disconnect GitHub** deletes Orbit's saved connection and pending authorization states. The GitHub App remains installed; revoke authorization/uninstall it in GitHub Settings if you also want to remove the GitHub grant. Every tool read checks the current backend connection, so an already running voice session loses GitHub access after disconnecting.

- **Setup shown / Connect disabled:** set the Client ID and client secret, then restart the API and worker. Never use App ID in place of Client ID.
- **Connected but no repositories:** install the App and select repositories. Refresh Connections after changing installation permissions.
- **Unavailable / access restricted:** check installation and read permissions, organization approval, or rate limits. Reconnect if authorization was revoked or expired.
- **State missing/expired:** start again in the same browser and hostname. Authorization states expire after ten minutes and cannot be reused.
- **GitHub tools unavailable by voice:** reconnect the browser voice session after authorizing GitHub.

This is Orbit's existing single-owner connection model: anyone authorized to use this Orbit backend can use the connected account. Before offering separate user accounts, credentials must be partitioned by authenticated user.

Implementation follows GitHub's [GitHub App user authorization](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app), [token refresh](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/refreshing-user-access-tokens), and [App permissions](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app) documentation.
