# 학습과 로컬 어댑터는 AWS 계산 ZIP에 포함하지 않는다.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.6.0+cpu
RUN pip install --no-cache-dir opencv-python-headless==4.11.0.86 numpy==2.2.6 scikit-learn==1.6.1 paho-mqtt==2.1.0 confluent-kafka==2.8.0 "psycopg[binary]==3.2.12" redis==5.2.1
WORKDIR /lab
