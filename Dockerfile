FROM python:3.12-slim
WORKDIR /app
COPY bot.py ./
COPY content ./content
COPY audio ./audio
ENV DATA_DIR=/data
CMD ["python", "bot.py"]
