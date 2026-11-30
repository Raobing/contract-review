"""兼容占位：原 misc.py 已按领域拆分，勿再在此新增业务路由。"""

from fastapi import APIRouter

router = APIRouter(tags=["misc-deprecated"])
