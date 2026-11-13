"""Run setup for the carrier selected by SIP_PROVIDER."""

import argparse
import asyncio
import json
import os

from dotenv import load_dotenv

from config import BACKEND_DIR


async def setup(*, check_only=False, provision=False):
    load_dotenv(BACKEND_DIR / ".env")
    provider = os.getenv("SIP_PROVIDER", "twilio").lower()
    if not provider:
        raise ValueError("No SIP carrier is configured. Complete carrier setup before placing calls.")
    if provider == "twilio":
        from integration.twilio.sip_setup import setup as selected_setup
    else:
        raise ValueError("The selected SIP carrier integration is not configured.")
    return await selected_setup(check_only=check_only, provision=provision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--provision", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(setup(check_only=args.check, provision=args.provision)), indent=2))
    except (ValueError, RuntimeError, KeyError) as error:
        if isinstance(error, KeyError):
            parser.exit(1, "SIP setup stopped: unexpected provider response; inspect resources before retrying.\n")
        parser.exit(1, f"SIP setup stopped: {error}\n")
