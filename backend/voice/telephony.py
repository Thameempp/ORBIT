"""Delay the outbound SIP greeting until the designated telephone answers."""

import asyncio
import json


def sip_dispatch_options(metadata: str) -> dict | None:
    try:
        value = json.loads(metadata or "{}")
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict) or "orbit_sip" not in value:
        return None
    options = value["orbit_sip"]
    if not isinstance(options, dict) or not isinstance(options.get("participant_identity"), str):
        raise ValueError("Invalid Orbit SIP dispatch metadata.")
    if not options["participant_identity"]:
        raise ValueError("SIP participant identity cannot be empty.")
    timeout = options.get("answer_timeout", 60)
    if isinstance(timeout, bool) or not isinstance(timeout, (float, int)) or not 5 <= timeout <= 120:
        raise ValueError("Invalid SIP answer timeout.")
    return {"participant_identity": options["participant_identity"], "answer_timeout": timeout}


async def wait_for_sip_answer(ctx, *, participant_identity: str, answer_timeout: float):
    async with asyncio.timeout(answer_timeout):
        await ctx.connect()
        participant = await ctx.wait_for_participant(identity=participant_identity)
        # Joining a room may happen during ringing. Only active means answered.
        while participant.attributes.get("sip.callStatus") != "active":
            await asyncio.sleep(0.1)
        return participant
