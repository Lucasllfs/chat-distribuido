FROM python:3.13-slim

WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY gunicorn.conf.py .

RUN useradd --uid 10001 --no-create-home app
USER 10001

EXPOSE 5000
CMD ["gunicorn", "-c", "gunicorn.conf.py"]
