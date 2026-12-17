FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./

# Non-root user; /app/data is the SQLite volume mount point
RUN useradd --create-home bitu && mkdir -p /app/data && chown bitu /app/data
USER bitu

CMD ["python", "bot.py"]
