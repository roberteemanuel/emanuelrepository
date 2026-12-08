FROM python:3.11-slim

WORKDIR /app
COPY nexusdesk /app/nexusdesk

ENV PYTHONUNBUFFERED=1
EXPOSE 17071

CMD ["python", "-m", "nexusdesk.relay_server"]
