FROM eclipse-temurin:21-jdk-jammy AS java
FROM python:3.14-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 JAVA_HOME=/opt/java/openjdk \
    PATH="/opt/java/openjdk/bin:${PATH}" HOME=/home/app

RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium chromium-driver fonts-liberation libnss3 libstdc++6 \
    mariadb-server mariadb-client maven tini ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=java /opt/java/openjdk /opt/java/openjdk
RUN useradd --create-home --uid 1000 app && mkdir /app && chown app:app /app
WORKDIR /app
COPY requirements.txt requirements-hosted.txt ./
RUN pip install -r requirements-hosted.txt
COPY --chown=app:app . .
USER app
RUN mvn -q dependency:get -Dartifact=com.mysql:mysql-connector-j:8.0.33 -Dtransitive=false
ENV AEROTEST_HOSTED_MODE=true AEROTEST_HOSTED_INTEGRATIONS_ENABLED=false AEROTEST_LOCAL_DB_ENABLED=true \
    FLASK_HOST=0.0.0.0 FLASK_PORT=10000 PORT=10000 \
    AEROTEST_LIVE_JIRA_ENABLED=false AEROTEST_LIVE_OPENAI_ENABLED=false \
    AEROTEST_LIVE_IRCTC_ENABLED=false AEROTEST_LIVE_SEARCH_ENABLED=false \
    AEROTEST_LIVE_LOGIN_POPUP_ENABLED=false \
    AEROTEST_LIVE_BOOKING_ENABLED=false AEROTEST_LIVE_PAYMENT_ENABLED=false \
    AEROTEST_LIVE_CANCELLATION_ENABLED=false AEROTEST_LIVE_REFUND_ENABLED=false \
    SELENIUM_PARALLEL=false SELENIUM_THREAD_COUNT=1 MAX_PARALLEL_STORIES=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MALLOC_ARENA_MAX=2
EXPOSE 10000
ENTRYPOINT ["tini", "--", "python", "deployment/render/entrypoint.py"]
