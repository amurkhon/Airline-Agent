FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# Before the code, so that a change of the code doesn't install everything again
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --no-create-home app
USER app

EXPOSE 8000
# exec: uvicorn gets the stop signal itself and can finish running replies.
# --no-proxy-headers: the app reads X-Forwarded-For itself, see app/api/client_ip.py.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-proxy-headers"]
