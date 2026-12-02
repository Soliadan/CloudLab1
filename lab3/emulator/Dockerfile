FROM python:3.13-slim
WORKDIR /app
COPY emulator.py ./
USER 65532:65532
ENTRYPOINT ["python", "-u", "emulator.py"]
