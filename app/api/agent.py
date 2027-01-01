from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencies import AgentDep
from app.api.security import WritingCaller
from app.schemas.memory import Content, Name, SubjectRef
from sample_agent.agent import AgentReply

router = APIRouter(prefix="/api/v1/agent", tags=["sample agent"])


class ChatRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "subject_ref": "demo-client",
                    "session_id": "demo-client-session-01",
                    "message": "Please speak to me in Hindi from now on.",
                }
            ]
        },
    )

    subject_ref: SubjectRef
    session_id: Name
    message: Content = Field(description="What the customer writes.")


@router.post("/chat", summary="Send one message to the sample support agent")
async def chat(body: ChatRequest, agent: AgentDep, _: WritingCaller) -> AgentReply:
    """The agent saves the facts it recognises, recalls what is known and answers from it. The
    answer shows every memory that was saved and recalled."""
    return await agent.reply(body.subject_ref, body.message, body.session_id)
