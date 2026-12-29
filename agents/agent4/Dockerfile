FROM python:3.15-slim
# Fester Nicht-root-Benutzer (Issue #344). Der Dienst schreibt nirgends hin, /app bleibt root-eigen und lesbar.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY --from=shared . /app_shared/
USER app
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8004"]
