FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY platform_shared ./platform_shared
COPY services/analytics ./services/analytics
COPY services/__init__.py ./services/__init__.py
ENV HRM_DATA_DIR=/data
EXPOSE 8004
CMD ["uvicorn", "services.analytics.app:app", "--host", "0.0.0.0", "--port", "8004"]
