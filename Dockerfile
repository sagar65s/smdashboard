FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CRUX_DATA=/tmp/cruxhub
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --timeout 180 --retries 10 -r requirements.txt && python -m pip check
RUN groupadd --gid 10001 studio && useradd -m --uid 10001 --gid 10001 studio
COPY main.py ai_agent.py chat_store.py workflow_agent.py check_workflow.py settings.py storage.py identity.py single_server.py providers.py publish.py channels.py google_access.py media_prep.py check_setup.py start_studio.py ./
COPY static/ ./static/
COPY policies/ ./policies/
USER 10001:10001
RUN python -c "import subprocess,imageio_ffmpeg; subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-version'],check=True)"
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=3).close()"]
CMD ["python","start_studio.py"]
