FROM python:3.12-slim
WORKDIR /app
COPY collector/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY collector/reliability.py collector/start.py collector/check_connection.py collector/inventory.py collector/make_inventory.py /app/
COPY collector/tests /app/tests
CMD ["python", "-u", "/app/start.py"]

