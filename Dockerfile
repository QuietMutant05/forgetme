# ForgetMe web app, ready for a Hugging Face Docker Space (port 7860) or any container host.
FROM python:3.11-slim
RUN useradd -m -u 1000 app
WORKDIR /home/app/site
COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt
COPY --chown=app src ./src
COPY --chown=app web ./web
COPY --chown=app data/demo_listings.csv ./data/demo_listings.csv
USER app
EXPOSE 7860
CMD ["uvicorn", "web.server:app", "--host", "0.0.0.0", "--port", "7860"]
