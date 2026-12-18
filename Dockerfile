FROM postgres:16-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv && rm -rf /var/lib/apt/lists/* && python3 -m venv /opt/venv
ENV PGBIN=/usr/lib/postgresql/16/bin PATH="/opt/venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY db db
COPY web web
COPY queries queries
COPY tests tests
RUN chown postgres:postgres /app
USER postgres
ENTRYPOINT []
CMD ["python", "launch.py"]
