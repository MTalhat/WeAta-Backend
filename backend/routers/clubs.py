"""Read-only directory. Only the student's approval endpoint can change membership."""
from contextlib import closing

from fastapi import APIRouter, Depends

import agent_records
import club_records
from persona import use_student

router = APIRouter(prefix="/api/clubs", tags=["clubs"], dependencies=[Depends(use_student)])


@router.get("")
def directory():
    with closing(agent_records.connect()) as conn:
        return {"clubs": club_records.clubs(conn), "events": club_records.events(conn)}
