# 애플리케이션 파일은 읽기 전용 볼륨으로 연결한다.
FROM python:3.12-slim
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /lab
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/lab:/dispatch:/identity:/fraud:/kitchen:/recommend
CMD ["uvicorn","lab:app","--host","0.0.0.0","--port","8000","--no-access-log"]
