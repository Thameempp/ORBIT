"""Check Twilio SIP access or register an existing Twilio trunk in LiveKit.

Provider trunk creation and its authentication are configured in Twilio Console.
No phone numbers are purchased and no account upgrades are attempted here.
"""

import argparse
import asyncio
import json
import os
import re

from dotenv import set_key
from livekit import api
from twilio.base.exceptions import TwilioException
from twilio.http.http_client import TwilioHttpClient
from twilio.rest import Client

from config import BACKEND_DIR
from services.sip_config import SIPSettings

TRUNK_NAME = "orbit-twilio-outbound"


class SIPAccessError(RuntimeError):
    pass


def check_twilio_access():
    missing = [name for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN") if not os.getenv(name)]
    if missing:
        raise ValueError("Missing settings: " + ", ".join(missing))
    client = Client(
        os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"],
        http_client=TwilioHttpClient(timeout=15, max_retries=0),
    )
    try:
        account = client.api.accounts(os.environ["TWILIO_ACCOUNT_SID"]).fetch()
        trunks = client.trunking.v1.trunks.list(limit=100)
    except TwilioException as error:
        # The SDK wraps page-fetch HTTP errors in a generic TwilioException.
        # Inspect the entitlement message, but never emit its raw response.
        if "not available on a Trial account" in str(error):
            raise SIPAccessError(
                "Twilio denied Elastic SIP Trunking access for this trial account "
                "(HTTP 401, code 20003). Ask Twilio to enable SIP access or use a "
                "SIP-enabled account. No resources were changed."
            ) from None
        raise SIPAccessError(
            "Twilio SIP access check failed. Check credentials and account permissions; "
            "no resources were changed."
        ) from None
    except Exception:
        raise SIPAccessError("Could not reach Twilio. No resources were changed.") from None
    return account.type, trunks


async def setup(*, check_only=False, provision=False):
    settings = SIPSettings.from_env(require_trunk=False)
    # Existing LiveKit trunks are runtime configuration. Their use does not
    # require access to Twilio's trunk-management API on every startup/call.
    if settings.trunk_id or check_only:
        return await inspect_existing_trunk(settings)
    account_type, provider_trunks = await asyncio.to_thread(check_twilio_access)
    if provision:
        # A successful entitlement check is mandatory before any provider write.
        from integration.twilio.provision import provision_twilio
        client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"],
                        http_client=TwilioHttpClient(timeout=15, max_retries=0))
        trunk = await asyncio.to_thread(provision_twilio, client, provider_trunks, settings.caller)
        provider_trunks = [trunk]
    domain = os.getenv("TWILIO_SIP_TRUNK_DOMAIN", "").strip().lower()
    username = os.getenv("TWILIO_SIP_AUTH_USERNAME", "").strip()
    password = os.getenv("TWILIO_SIP_AUTH_PASSWORD", "")
    if not re.fullmatch(r"[a-z0-9-]+\.pstn\.twilio\.com", domain):
        raise ValueError("Set TWILIO_SIP_TRUNK_DOMAIN to your actual <name>.pstn.twilio.com hostname.")
    if not username or not password:
        raise ValueError("Set the SIP credential-list username/password; do not use your Twilio auth token.")
    if not any(trunk.domain_name == domain for trunk in provider_trunks):
        raise ValueError("No Twilio trunk matches TWILIO_SIP_TRUNK_DOMAIN. Configure it in Twilio Console first.")
    lk = api.LiveKitAPI(url=settings.url, api_key=settings.api_key, api_secret=settings.api_secret)
    try:
        existing = await lk.sip.list_outbound_trunk(api.ListSIPOutboundTrunkRequest())
        named = [trunk for trunk in existing.items if trunk.name == TRUNK_NAME]
        if len(named) > 1:
            raise ValueError("Multiple Orbit trunks exist. Resolve them in LiveKit before continuing.")
        if named:
            trunk = named[0]
            if trunk.address != domain or list(trunk.numbers) != [settings.caller] or trunk.auth_username != username:
                raise ValueError("Existing Orbit trunk differs from these settings. Review it in LiveKit Telephony.")
            # Stored credentials cannot be assumed readable. Password rotation
            # must be applied to the existing trunk in LiveKit as well as Twilio.
        else:
            trunk = await lk.sip.create_outbound_trunk(api.CreateSIPOutboundTrunkRequest(
                trunk=api.SIPOutboundTrunkInfo(
                    name=TRUNK_NAME, address=domain, numbers=[settings.caller],
                    auth_username=username, auth_password=password,
                    transport=api.SIP_TRANSPORT_TCP,
                ),
            ))
        set_key(str(BACKEND_DIR / ".env"), "LIVEKIT_SIP_OUTBOUND_TRUNK_ID", trunk.sip_trunk_id)
        set_key(str(BACKEND_DIR / ".env"), "SIP_OUTBOUND_TRUNK_ID", trunk.sip_trunk_id)
        return {"livekit_outbound_trunk_id": trunk.sip_trunk_id, "created": not bool(named)}
    except ValueError:
        raise
    except Exception:
        raise SIPAccessError(
            "LiveKit trunk setup or saving its ID failed. Inspect LiveKit Telephony "
            "before retrying; an Orbit trunk may already exist."
        ) from None
    finally:
        await lk.aclose()


def trunk_management_status(client):
    """Read the exact HTTP status/code, including SDK-wrapped page errors."""
    try:
        response = client.request("GET", "https://trunking.twilio.com/v1/Trunks",
                                  params={"PageSize": 1}, timeout=10, allow_redirects=False)
        body = json.loads(response.text)
        allowed = 200 <= response.status_code < 300
        message = str(body.get("message", ""))
        return {
            "trunk_management_checked": True,
            "trunk_management_allowed": allowed,
            "trunk_management_http_status": response.status_code,
            "trunk_management_error_code": body.get("code"),
            "trunk_management_trial_denied": "not available on a Trial account" in message,
        }
    except Exception:
        return {"trunk_management_checked": False, "trunk_management_allowed": None}


async def inspect_existing_trunk(settings):
    def account_status():
        try:
            client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"],
                            http_client=TwilioHttpClient(timeout=10, max_retries=0))
            account = client.api.accounts(os.environ["TWILIO_ACCOUNT_SID"]).fetch()
            owned = client.incoming_phone_numbers.list(phone_number=settings.caller, limit=1)
            verified = client.outgoing_caller_ids.list(phone_number=settings.caller, limit=1)
            return {"account_type": account.type, "account_status": account.status,
                    "credentials_valid": True, "caller_owned": bool(owned),
                    "caller_verified": bool(verified), "caller_eligible": bool(owned or verified),
                    **trunk_management_status(client)}
        except Exception:
            raise SIPAccessError("Twilio account inspection failed; check Orbit's credentials.") from None

    account = await asyncio.to_thread(account_status)
    lk = api.LiveKitAPI(url=settings.url, api_key=settings.api_key, api_secret=settings.api_secret)
    try:
        trunks = await lk.sip.list_outbound_trunk(api.ListSIPOutboundTrunkRequest())
        trunk = next((item for item in trunks.items if item.sip_trunk_id == settings.trunk_id), None)
        return {**account, "trial_mode": settings.trial_mode,
                "configured_trunk_exists": trunk is not None,
                "routes_to_twilio": bool(trunk and trunk.address.endswith(".pstn.twilio.com")),
                "caller_matches_trunk": bool(trunk and settings.caller in trunk.numbers),
                "outbound_trunk_count": len(trunks.items),
                "runtime_call_tested": False}
    except Exception:
        raise SIPAccessError("Could not inspect the configured LiveKit outbound trunk.") from None
    finally:
        await lk.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check Twilio access without changing resources")
    parser.add_argument("--provision", action="store_true", help="Create/reuse native Twilio SIP resources before registering LiveKit")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(setup(check_only=args.check, provision=args.provision)), indent=2))
    except (ValueError, RuntimeError) as error:
        parser.exit(1, f"SIP setup blocked: {error}\n")
