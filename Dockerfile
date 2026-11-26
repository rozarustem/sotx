FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# Static files are baked into the image and served by WhiteNoise (no separate web server needed).
RUN SECRET_KEY=build-only DEBUG=0 python manage.py collectstatic --noinput

# media/ exists in the image so a mounted volume inherits the app user's ownership (docker-compose).
RUN mkdir -p /app/media && useradd --create-home app && chown -R app /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health/')" || exit 1
CMD ["sh", "-c", "python manage.py migrate_safe && exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers ${WEB_CONCURRENCY:-3} --access-logfile -"]
