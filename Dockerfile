FROM python:3.12-slim
ARG DOCINTEL_CPU_ONLY=false
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /workspace
COPY pyproject.toml requirements.lock ./
COPY app ./app
RUN if [ "$DOCINTEL_CPU_ONLY" = "true" ]; then \
      grep -vE '^(torch==|nvidia-|cuda-|triton==)' requirements.lock > /tmp/requirements-cpu.lock && \
      TORCH_SPEC=$(grep -E '^torch==' requirements.lock | head -n 1) && \
      pip install --no-deps -r /tmp/requirements-cpu.lock && \
      pip install --no-deps --index-url https://download.pytorch.org/whl/cpu "$TORCH_SPEC" && \
      rm -f /tmp/requirements-cpu.lock; \
    else \
      pip install -r requirements.lock; \
    fi && pip install --no-deps .
COPY THIRD_PARTY_NOTICES.md ./
COPY scripts ./scripts
COPY benchmarks ./benchmarks
COPY sample_docs ./sample_docs
RUN useradd --create-home docintel && mkdir /data && chown docintel:docintel /data
USER docintel
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
