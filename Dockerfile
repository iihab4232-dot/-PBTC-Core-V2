FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY pbtc ./pbtc
ENTRYPOINT ["python", "-m", "pbtc.cli"]
