"""Owner-authorized connection recovery; OAuth remains browser-bound."""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from routes.calls import require_api_token
from services.connection_repair import Provider, repair_connections

router = APIRouter(prefix='/api/v1/connections', tags=['Connections'], dependencies=[Depends(require_api_token)])


class RepairInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    provider: Provider = 'all'


@router.post('/repair')
async def repair(payload: RepairInput):
    return JSONResponse(await repair_connections(payload.provider), headers={'Cache-Control': 'no-store'})
