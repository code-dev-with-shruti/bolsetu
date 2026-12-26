FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt requirements-postgres.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-postgres.txt
COPY . .
ENV HOST=0.0.0.0
EXPOSE 8000
CMD ["python", "app.py"]
