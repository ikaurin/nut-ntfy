FROM python:3-alpine
WORKDIR /app
COPY nut_monitor.py .
CMD ["python3", "nut_monitor.py"]
