FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/service
WORKDIR /service
COPY services/lead_scoring_api/requirements.txt /service/requirements.txt
RUN python -m pip install --upgrade pip && pip install --no-cache-dir -r requirements.txt
COPY services/lead_scoring_api/app /service/app
COPY shared /service/shared
RUN groupadd --gid 1000 app && useradd --uid 1000 --gid app --create-home app && chown -R app:app /service
USER app
EXPOSE 8001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
