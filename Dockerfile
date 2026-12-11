FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SANAD_DB=/data/sanad.db
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sanad ./sanad
COPY data ./data
RUN useradd --create-home app && mkdir -p /data && chown -R app /app /data
USER app
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["uvicorn", "sanad.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
