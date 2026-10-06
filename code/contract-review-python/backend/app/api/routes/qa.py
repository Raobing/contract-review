"""智能问答相关路由。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_user_id
from app.db.models import QaHistory
from app.db.session import get_db
from app.services.llm.chat import call_json_llm
from app.services.rag.knowledge import ensure_seed_knowledge, get_relevant_knowledge

router = APIRouter(tags=["qa"])


@router.get("/qa/history/{session_id}")
def qa_history(session_id: str, request: Request, db: Session = Depends(get_db), contractId: str | None = None):
    require_user_id(request)
    query = select(QaHistory).where(QaHistory.session_id == session_id)
    if contractId == "none":
        query = query.where(QaHistory.contract_id.is_(None))
    elif contractId and str(contractId).isdigit():
        query = query.where(QaHistory.contract_id == int(contractId))
    rows = db.execute(query.order_by(QaHistory.created_at.asc())).scalars().all()
    return [{"role": r.role, "content": r.content} for r in rows]


@router.post("/qa/ask")
def qa_ask(payload: dict, request: Request, db: Session = Depends(get_db)):
    user_id = require_user_id(request)
    question = payload.get("question") or payload.get("q") or ""
    session_id = payload.get("sessionId") or "default"
    contract_id = payload.get("contractId")
    ensure_seed_knowledge(db)
    evidence = get_relevant_knowledge(db, question, limit=5)
    answer = call_json_llm(f"基于依据回答用户问题，输出 JSON {{answer, citations}}。问题：{question}\n依据：{evidence}")
    text = answer.get("answer") if isinstance(answer, dict) else str(answer)
    db.add(QaHistory(session_id=session_id, contract_id=contract_id, tenant_id="default", role="user", content=question))
    db.add(QaHistory(session_id=session_id, contract_id=contract_id, tenant_id="default", role="assistant", content=text))
    db.commit()
    return {"answer": text, "citations": evidence, "userId": user_id}


@router.post("/qa/ask-stream")
def qa_ask_stream(payload: dict, request: Request, db: Session = Depends(get_db)):
    require_user_id(request)
    question = payload.get("question") or ""
    session_id = payload.get("sessionId") or "default"
    contract_id = payload.get("contractId")
    ensure_seed_knowledge(db)
    evidence = get_relevant_knowledge(db, question, limit=5)
    answer = call_json_llm(f"基于依据回答用户问题，输出 JSON {{answer, citations}}。问题：{question}\n依据：{evidence}")
    text = answer.get("answer") if isinstance(answer, dict) else str(answer)
    if not text:
        text = "当前知识库未检索到足够依据，请补充更具体的问题或上传相关合同后再问。"
    db.add(QaHistory(session_id=session_id, contract_id=contract_id, tenant_id="default", role="user", content=question))
    db.add(QaHistory(session_id=session_id, contract_id=contract_id, tenant_id="default", role="assistant", content=text))
    db.commit()

    def gen():
        for chunk in [text[i : i + 24] for i in range(0, len(text), 24)]:
            yield f"event: delta\ndata: {json.dumps({'content': chunk}, ensure_ascii=False)}\n\n"
        yield f"event: done\ndata: {json.dumps({'answer': text, 'citations': evidence}, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/qa/ask-stream")
def qa_ask_stream_get():
    def gen():
        yield f"event: error\ndata: {json.dumps({'error': '请使用 POST 方式提交问题。'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")
