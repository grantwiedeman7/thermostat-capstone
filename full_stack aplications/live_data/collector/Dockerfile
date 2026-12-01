FROM python:3.12-slim
WORKDIR /app
COPY collector/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY collector/reliability.py collector/start.py collector/check_connection.py collector/addresses.py collector/address_control.py collector/verify_candidates.py collector/supervisor.py /app/
COPY collector/tests /app/tests
CMD ["python", "-u", "/app/supervisor.py"]

