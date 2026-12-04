# database.py
import os
from urllib.parse import quote_plus

from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, scoped_session

# 接続情報は環境変数から読み込む（docker-compose.yml が .env の値を渡す）。
# パスワードが未設定なら起動時に KeyError で止める。
DATABASE_URL = "postgresql://{user}:{password}@{host}:{port}/{db}".format(
    user=quote_plus(os.environ.get("POSTGRES_USER", "user")),
    password=quote_plus(os.environ["POSTGRES_PASSWORD"]),
    host=os.environ.get("POSTGRES_HOST", "db"),
    port=os.environ.get("POSTGRES_PORT", "5432"),
    db=os.environ.get("POSTGRES_DB", "compile_results"),
)

engine = create_engine(DATABASE_URL)
SessionLocal = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=engine))

Base = declarative_base()
