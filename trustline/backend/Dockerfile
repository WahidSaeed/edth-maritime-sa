FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml .
RUN pip install --no-cache-dir -e ".[geo]"
COPY trustline ./trustline
EXPOSE 8000
CMD ["uvicorn", "trustline.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
