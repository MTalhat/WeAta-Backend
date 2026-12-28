from fastapi import APIRouter, Depends
from pydantic import BaseModel

from persona import use_student

router = APIRouter(prefix="/api/memory", tags=["Memory"], dependencies=[Depends(use_student)])


class Settings(BaseModel):
    enabled: bool


@router.get("")
def list_memory():
    return {"enabled": False, "records": []}


@router.put("")
def set_memory(body: Settings):
    return list_memory()


@router.delete("/{record_id}")
def delete_one(record_id: int):
    return list_memory()


@router.delete("")
def delete_all():
    return list_memory()
