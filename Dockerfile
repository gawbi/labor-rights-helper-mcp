FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
COPY data/laws.jsonl data/annex.jsonl data/min_wage.json data/cases.jsonl data/
EXPOSE 8000
CMD ["python", "server.py"]
