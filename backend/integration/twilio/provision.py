"""Native Twilio SIP provisioning, called only after SIP access is confirmed."""

import os
import secrets
from uuid import uuid4

from dotenv import set_key

from config import BACKEND_DIR

NAME = "orbit-twilio-outbound"


def save(**values):
    for key, value in values.items():
        set_key(str(BACKEND_DIR / ".env"), key, str(value))
        os.environ[key] = str(value)


def provision_twilio(client, trunks, caller):
    """Reuse or create one trunk and credential list; never buy or route numbers."""
    try:
        owned = client.incoming_phone_numbers.list(phone_number=caller, limit=1)
        verified = [] if owned else client.outgoing_caller_ids.list(phone_number=caller, limit=1)
        if not owned and not verified:
            raise ValueError("TWILIO_PHONE_NUMBER must be account-owned or a verified caller ID.")
        domain = os.getenv("TWILIO_SIP_TRUNK_DOMAIN", "").strip()
        trunk_sid = os.getenv("TWILIO_SIP_TRUNK_SID", "").strip()
        matches = [trunk for trunk in trunks if (
            trunk.sid == trunk_sid if trunk_sid else
            (trunk.domain_name == domain if domain else trunk.friendly_name == NAME)
        )]
        if len(matches) > 1 or (trunk_sid and not matches):
            raise ValueError("Select one existing Twilio SIP trunk belonging to this account.")
        if matches:
            trunk = matches[0]
            if domain and trunk.domain_name != domain:
                raise ValueError("TWILIO_SIP_TRUNK_SID and TWILIO_SIP_TRUNK_DOMAIN do not match.")
        else:
            domain = domain or f"orbit-{uuid4().hex[:16]}.pstn.twilio.com"
            save(TWILIO_SIP_TRUNK_DOMAIN=domain)
            trunk = client.trunking.v1.trunks.create(friendly_name=NAME, domain_name=domain)
        save(TWILIO_SIP_TRUNK_SID=trunk.sid, TWILIO_SIP_TRUNK_DOMAIN=trunk.domain_name)

        lists = client.api.v2010.account.sip.credential_lists
        list_sid = os.getenv("TWILIO_SIP_CREDENTIAL_LIST_SID", "").strip()
        inventory = lists.list(limit=100)
        if len(inventory) >= 100:
            raise ValueError("Credential-list inventory reached the setup limit; review it manually before continuing.")
        matches = [item for item in inventory if (item.sid == list_sid if list_sid else item.friendly_name == NAME)]
        if len(matches) > 1 or (list_sid and not matches):
            raise ValueError("Select one SIP Credential List belonging to this account.")
        credential_list = matches[0] if matches else lists.create(friendly_name=NAME)
        save(TWILIO_SIP_CREDENTIAL_LIST_SID=credential_list.sid)
        credentials = lists(credential_list.sid).credentials
        existing = credentials.list(limit=100)
        username = os.getenv("TWILIO_SIP_AUTH_USERNAME", "").strip()
        password = os.getenv("TWILIO_SIP_AUTH_PASSWORD", "")
        if existing:
            if not username or not password or not any(item.username == username for item in existing):
                raise ValueError("Existing SIP credentials require their matching username/password in .env; no password was rotated.")
        else:
            username = username or "orbit" + secrets.token_hex(6)
            password = password or "Aa1!" + secrets.token_urlsafe(24)
            if len(password) < 12 or not any(c.isdigit() for c in password) or not any(c.isupper() for c in password) or not any(c.islower() for c in password):
                raise ValueError("SIP password must be at least 12 characters with uppercase, lowercase and a digit.")
            save(TWILIO_SIP_AUTH_USERNAME=username, TWILIO_SIP_AUTH_PASSWORD=password)
            credentials.create(username=username, password=password)

        attached = client.trunking.v1.trunks(trunk.sid).credentials_lists
        if not any(item.sid == credential_list.sid for item in attached.list(limit=100)):
            attached.create(credential_list_sid=credential_list.sid)
        return trunk
    except ValueError:
        raise
    except Exception:
        # A lost POST response can still have created a resource. Saved IDs and
        # domain permit reconciliation; no automatic retry or fallback is used.
        raise RuntimeError("Twilio SIP provisioning failed. Inspect saved IDs and Twilio Console before retrying; some resources may already exist.") from None
