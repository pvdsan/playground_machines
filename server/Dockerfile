FROM --platform=linux/amd64 python:3.12-slim

WORKDIR /usr/src/app
ENV PYTHONUNBUFFERED=1

COPY . .

COPY server/requirements.txt ./requirements.txt
RUN apt-get update && apt-get install -y build-essential git && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt

COPY server/ .

ENV MODULE_NAME="app.main"
ENV VARIABLE_NAME="app"
ENV WORKERS="1"
ENV WORKER_CLASS="uvicorn.workers.UvicornWorker"
ENV TIMEOUT="360"

CMD gunicorn "$MODULE_NAME:$VARIABLE_NAME" \
      --workers $WORKERS --worker-class $WORKER_CLASS \
      --timeout $TIMEOUT --bind 0.0.0.0:$PORT