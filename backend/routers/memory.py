from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool

import memory_records
from persona import use_student

router = APIRouter(prefix="/api/memory", tags=["Memory"], dependencies=[Depends(use_student)])


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


@router.get("")
def list_memory():
    return memory_records.state()


@router.put("")
def set_memory(body: Settings):
    memory_records.change(enabled=body.enabled)
    return list_memory()


@router.delete("/{record_id}")
def delete_one(record_id: int):
    if not memory_records.change(record_id=record_id):
        raise HTTPException(404, "Hafıza kaydı bulunamadı.")
    return list_memory()


@router.delete("")
def delete_all():
    memory_records.change()
    return list_memory()
