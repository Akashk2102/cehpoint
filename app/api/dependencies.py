from typing import Annotated

from fastapi import Depends, Request

from app.services.memory_writer import MemoryWriter
from app.services.recall import RecallService


def get_writer(request: Request) -> MemoryWriter:
    return request.app.state.writer


def get_recall_service(request: Request) -> RecallService:
    return request.app.state.recall_service


WriterDep = Annotated[MemoryWriter, Depends(get_writer)]
RecallDep = Annotated[RecallService, Depends(get_recall_service)]
