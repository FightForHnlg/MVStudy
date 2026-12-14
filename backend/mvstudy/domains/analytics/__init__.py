"""08 号业务域：事件去重、指标口径、班级统计及周报。

对外导出 E1 接收能力，供 3/4/5/6/9 号作为事件生产方调用（服务内部，非 HTTP）。
"""

from .events import EventConflict, InvalidEvent, record_event

__all__ = [
    "EventConflict",
    "InvalidEvent",
    "record_event",
]
