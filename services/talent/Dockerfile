FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY platform_shared ./platform_shared
COPY services/talent ./services/talent
COPY services/__init__.py ./services/__init__.py
ENV HRM_DATA_DIR=/data
EXPOSE 8003
CMD ["uvicorn", "services.talent.app:app", "--host", "0.0.0.0", "--port", "8003"]
