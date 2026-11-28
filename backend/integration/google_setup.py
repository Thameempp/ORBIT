"""Connect Orbit's single-owner Gmail, Google Tasks and Google Calendar account."""

import argparse
import asyncio
import json
import webbrowser

from services.google_auth import GoogleIntegrationError, GoogleSettings
from services.google_client import GoogleClient, resource_id


def authorize(settings):
    """Open the web application's connection page; OAuth finishes in FastAPI."""
    from services.google_oauth import connect_url
    url = connect_url()
    webbrowser.open(url)
    return url


async def check_connection(settings=None):
    settings = settings or GoogleSettings.from_env()
    report = {"oauth_client_configured": settings.client_file.is_file(),
              "token_present": settings.token_file.is_file(), "connected": False,
              "timezone": settings.timezone, "owner_phone_configured": bool(settings.owner_phone)}
    if not report["token_present"]:
        return {**report, "setup_required": "Open /api/v1/google/connect in Orbit to sign in. See GOOGLE_SETUP.md."}
    client = GoogleClient(settings)
    checks = {}
    for name, path, params in (
        ("gmail", "/profile", None),
        ("tasks", "/users/@me/lists", {"maxResults": 1}),
        ("calendar", "/calendars/" + resource_id(settings.calendar_id) + "/events", {"maxResults": 1}),
    ):
        try:
            result = await client.request(name, "GET", path, params=params)
            checks[name] = {"connected": True}
            if name == "gmail":
                report["email_address"] = result.get("emailAddress")
        except GoogleIntegrationError as error:
            checks[name] = {"connected": False, "error": str(error), "code": error.code}
    return {**report, "connected": all(x["connected"] for x in checks.values()), "services": checks}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--authorize", action="store_true", help="Open Orbit's web Google connection page (requires the API to be running)")
    group.add_argument("--check", action="store_true", help="Read-only connection check; does not read message bodies or write data")
    args = parser.parse_args()
    try:
        settings = GoogleSettings.from_env()
        if args.authorize:
            print("Connect Google through Orbit: " + authorize(settings))
        else:
            print(json.dumps(asyncio.run(check_connection(settings)), indent=2))
    except ImportError:
        parser.exit(1, "Install dependencies first: .venv/bin/python -m pip install -r requirements.txt\n")
    except (GoogleIntegrationError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
