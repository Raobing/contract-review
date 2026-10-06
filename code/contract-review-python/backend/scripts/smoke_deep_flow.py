"""深链路 API smoke：登录 → 上传 → 预分析 → 审查 → 风险处理 → 风控评估 → 提交审批。

用法（backend 目录，后端需已启动）:
  python scripts/smoke_deep_flow.py [http://127.0.0.1:3000]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3000"
FIXTURE = Path(__file__).resolve().parent / "_fixture_contract.txt"


def _ensure_fixture() -> Path:
    if not FIXTURE.exists():
        FIXTURE.write_text(
            "采购合同\n甲方应在30日内付款。\n双方因本合同发生争议，提交仲裁委员会仲裁。\n违约方承担违约金。\n",
            encoding="utf-8",
        )
    return FIXTURE


def main() -> int:
    steps: list[dict] = []
    fixture = _ensure_fixture()

    with httpx.Client(base_url=BASE, timeout=60.0) as client:
        # login
        login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        if login.status_code != 200:
            login = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        steps.append({"step": "login", "status": login.status_code})
        if login.status_code != 200:
            print(json.dumps({"ok": False, "steps": steps, "body": login.text}, ensure_ascii=False, indent=2))
            return 1
        token = login.json()["token"]
        user_id = login.json().get("user", {}).get("id")
        headers = {"Authorization": f"Bearer {token}", "X-User-ID": str(user_id)}

        # upload
        with fixture.open("rb") as fp:
            up = client.post(
                "/api/contracts/upload",
                headers=headers,
                data={"sensitivityLevel": "internal"},
                files={"file": (fixture.name, fp, "text/plain")},
            )
        steps.append({"step": "upload", "status": up.status_code})
        if up.status_code != 200:
            print(json.dumps({"ok": False, "steps": steps, "body": up.text}, ensure_ascii=False, indent=2))
            return 1
        contract_id = up.json()["contractId"]

        # pre-analyze
        pre = client.post("/api/contracts/pre-analyze", headers=headers, json={"contractId": contract_id})
        steps.append({"step": "pre_analyze", "status": pre.status_code})
        if pre.status_code != 200:
            print(json.dumps({"ok": False, "steps": steps, "body": pre.text}, ensure_ascii=False, indent=2))
            return 1
        pre_data = pre.json()

        # analyze
        ana = client.post(
            "/api/contracts/analyze",
            headers=headers,
            json={"contractId": contract_id, "userPerspective": "甲方", "preAnalysisData": pre_data},
        )
        steps.append({"step": "analyze", "status": ana.status_code, "body": ana.json() if ana.status_code < 500 else ana.text})
        if ana.status_code not in {200, 202}:
            print(json.dumps({"ok": False, "steps": steps}, ensure_ascii=False, indent=2))
            return 1
        job_id = ana.json().get("jobId")

        # poll
        done = False
        last = {}
        for _ in range(60):
            st = client.get(f"/api/contracts/analyze-status/{contract_id}", headers=headers)
            last = st.json() if st.status_code == 200 else {}
            status = (last.get("status") or last.get("job", {}).get("status") or "").lower()
            if status in {"completed", "success", "done", "failed", "error", "cancelled"}:
                done = status in {"completed", "success", "done"}
                break
            time.sleep(1.0)
        steps.append({"step": "analyze_wait", "done": done, "jobId": job_id, "last": last})

        # sync risks from analysis then resolve open
        sync = client.post(f"/api/risks/contracts/{contract_id}/sync-from-analysis", headers=headers)
        risks = client.get(f"/api/risks/contracts/{contract_id}", headers=headers)
        risk_items = []
        if risks.status_code == 200:
            payload = risks.json()
            risk_items = payload.get("items") or []
        resolved = 0
        for item in risk_items:
            rid = item.get("id")
            if not rid or (item.get("status") or "open") != "open":
                continue
            r = client.patch(f"/api/risks/{rid}", headers=headers, json={"status": "resolved"})
            if r.status_code == 200:
                resolved += 1
        steps.append(
            {
                "step": "resolve_risks",
                "syncStatus": sync.status_code,
                "status": risks.status_code,
                "resolved": resolved,
                "total": len(risk_items),
            }
        )

        # risk assess
        assess = client.post(f"/api/risk-control/contracts/{contract_id}/assess", headers=headers)
        steps.append({"step": "risk_assess", "status": assess.status_code, "body": assess.json() if assess.status_code == 200 else assess.text})

        # ensure cleared for approval when needed
        if assess.status_code == 200 and assess.json().get("conclusion") != "pass":
            # 强制将开放风险清掉后再评一次（演示闭环）
            for item in risk_items:
                rid = item.get("id")
                if rid:
                    client.patch(f"/api/risks/{rid}", headers=headers, json={"status": "resolved"})
            assess2 = client.post(f"/api/risk-control/contracts/{contract_id}/assess", headers=headers)
            steps.append({"step": "risk_assess_retry", "status": assess2.status_code, "body": assess2.json() if assess2.status_code == 200 else assess2.text})

        # submit approval
        sub = client.post(f"/api/approvals/contracts/{contract_id}/submit", headers=headers)
        steps.append({"step": "submit_approval", "status": sub.status_code, "body": sub.json() if sub.headers.get("content-type", "").startswith("application/json") else sub.text})

        # embedding status note
        emb = client.get("/api/system/config-check", headers=headers)
        emb_body = emb.json() if emb.status_code == 200 else {}
        steps.append(
            {
                "step": "embedding_note",
                "status": emb.status_code,
                "allowLlmMock": emb_body.get("allowLlmMock"),
                "hint": "配置 EMBEDDING_API_KEY 后运行 scripts/check_embedding_milvus.py",
            }
        )

    ok = (
        steps[0]["status"] == 200
        and any(s.get("step") == "upload" and s.get("status") == 200 for s in steps)
        and any(s.get("step") == "analyze" and s.get("status") in {200, 202} for s in steps)
        and any(s.get("step") == "risk_assess" and s.get("status") == 200 for s in steps)
        and any(s.get("step") == "submit_approval" and s.get("status") in {200, 202} for s in steps)
    )
    report = {"ok": ok, "base": BASE, "contractId": contract_id, "steps": steps}
    out = Path(__file__).resolve().parent / "_smoke_deep_last.json"
    out.write_text(json.dumps(report, ensure_ascii=True, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
