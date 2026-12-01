FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY fetch_outdoor_temp.py .
CMD ["python", "fetch_outdoor_temp.py"]