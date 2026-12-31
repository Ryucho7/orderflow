# 판매·입고 가상 실습용 통신 어댑터
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir confluent-kafka==2.8.0 "psycopg[binary]==3.2.12" redis==5.2.1 paho-mqtt==2.1.0 websockets==15.0.1
WORKDIR /lab
