# 합성 차량 위치와 OCPP 1.6J 통신을 내부 네트워크에서만 검증한다.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir websockets==15.0.1 ocpp==2.0.0 confluent-kafka==2.8.0 "psycopg[binary]==3.2.12" redis==5.2.1
WORKDIR /lab
