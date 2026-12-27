"""Read-only directory. Only the student's approval endpoint can change membership."""
from contextlib import closing

from fastapi import APIRouter

import agent_records
import club_records

router = APIRouter(prefix="/api/clubs", tags=["clubs"])


@router.get("")
def directory():
    with closing(agent_records.connect()) as conn:
        return {"clubs": club_records.clubs(conn), "events": club_records.events(conn)}
