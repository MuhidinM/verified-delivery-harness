# Front door container. Render passes the port in $PORT; 7860 locally.
FROM python:3.13-slim

# git: every product gets its own repo
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'

RUN useradd -m -u 1000 user
# by number: a host that allows no root image can check it
USER 1000
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH PYTHONUNBUFFERED=1 \
    STORE_PATH=/home/user/app/state/harness.db DATA_ROOT=/home/user/app
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

COPY --chown=user . .
RUN mkdir -p state

EXPOSE 7860
CMD ["sh", "-c", "uvicorn harness.frontdoor:app --host 0.0.0.0 --port ${PORT:-7860}"]
