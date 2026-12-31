# 모델 학습과 공간 연산, 그래프 검증에 사용하는 로컬 실습 환경이다.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir xgboost-cpu==3.1.2 ortools==9.14.6206 "psycopg[binary]==3.2.12" neo4j==5.28.2
ENV PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=2
WORKDIR /lab
