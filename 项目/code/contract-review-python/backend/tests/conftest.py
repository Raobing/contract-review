"""pytest 默认在请求内执行审查，避免用例等待外部 worker。"""

import os

os.environ.setdefault("ANALYSIS_EXECUTOR", "inline")
