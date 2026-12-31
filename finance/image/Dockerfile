# 합성 입출금의 메시지 중복과 원장 일치만 확인하는 로컬 검사기다.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir confluent-kafka==2.8.0 "psycopg[binary]==3.2.12" redis==5.2.1
WORKDIR /lab
