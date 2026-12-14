"""03 号业务域：算法登记、入队、执行、运行状态和产物（A1–A3）。

对外公开入口（供 6 号助教、2 号案例、实验页复用）：
- create_experiments_app：本地测试宿主；01 号接入后改用正式 create_app 注册 experiments_api
- experiments_api：领域 Blueprint
- list_algorithms / get_algorithm：算法登记目录
- register_local_file：本地样例文件登记（F1 就绪后由 F1 上传替代）
"""
from . import models  # 注册算法表元数据，登记逻辑仍由 registry 提供。
from .dev_app import create_experiments_app
from .registry import get_algorithm, list_algorithms
from .routes import experiments_api  # 03/14 号票的本地样例宿主（dev_app 与权限测试用）
from .routes_jobs import register_experiments  # 20 号票：正式宿主的持久队列 A1–A3
from .store import register_local_file

__all__ = [
    "create_experiments_app",
    "experiments_api",
    "list_algorithms",
    "get_algorithm",
    "register_local_file",
    "register_experiments",
]
