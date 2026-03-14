FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN pip install --no-cache-dir \
    requests>=2.32.3 \
    beautifulsoup4>=4.12.3 \
    python-dotenv>=1.0.1

COPY main.py /app/main.py

CMD ["python", "main.py"]
