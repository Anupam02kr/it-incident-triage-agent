FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY app ./app
COPY mock_services ./mock_services
COPY data ./data
COPY evaluation ./evaluation
COPY pyproject.toml ./

RUN mkdir -p /app/data/chroma_db

EXPOSE 8000 8001 8501

CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
