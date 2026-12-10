FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY static static
ENV HOST=0.0.0.0 PORT=8001 INDEX_DATA=/data DOWNLOAD_DIR=/downloads PYTHONUNBUFFERED=1
EXPOSE 8001
CMD ["python", "server.py"]
