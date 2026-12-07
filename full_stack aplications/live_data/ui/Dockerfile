FROM python:3.12-slim
WORKDIR /app
COPY collector/requirements.txt /app/requirements.txt
COPY ui/requirements.txt /app/ui-requirements.txt
RUN pip install --no-cache-dir -r requirements.txt -r ui-requirements.txt
COPY collector/reliability.py collector/start.py collector/addresses.py collector/verify_candidates.py /app/
COPY ui/readings.py ui/logic.py ui/app.py /app/
COPY ui/templates /app/templates
COPY ui/static /app/static
CMD ["python", "-u", "/app/app.py"]
