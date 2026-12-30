FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /workspace
COPY pyproject.toml requirements.lock ./
COPY app ./app
RUN pip install -r requirements.lock && pip install --no-deps .
COPY THIRD_PARTY_NOTICES.md ./
COPY scripts ./scripts
COPY benchmarks ./benchmarks
COPY sample_docs ./sample_docs
RUN useradd --create-home docintel && mkdir /data && chown docintel:docintel /data
USER docintel
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
