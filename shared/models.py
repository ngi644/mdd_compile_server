# models.py
from sqlalchemy import Column, String, LargeBinary, DateTime, Integer, func
from datetime import datetime
from .database import Base


class TaskResult(Base):
    """ タスクの実行結果を保存するテーブル
    """
    __tablename__ = "task_results"

    task_id = Column(String, primary_key=True, index=True)
    user_id = Column(String)
    trace_back = Column(String)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow())
    modified_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow(), onupdate=datetime.utcnow())
    result = Column(LargeBinary)


class FlashLog(Base):
    """ デバイスへの書き込み（micro:bit の WebUSB、M5Stack の WebSerial）の記録

    ブラウザの書き込みページから、書き込みの開始・成功・失敗などの場面ごとに送られる。
    """
    __tablename__ = "flash_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String, index=True, nullable=False)
    event = Column(String, nullable=False)      # 場面（flash_click、flash_success など）
    detail = Column(String)                     # エラーの内容など
    elapsed_ms = Column(Integer)                # 書き込みページを開いてからの経過時間（ミリ秒）
    user_agent = Column(String)                 # ブラウザと OS の種類
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
