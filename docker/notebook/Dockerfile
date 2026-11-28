FROM python:3.11.18-slim-bookworm

COPY notebooks/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --requirement /tmp/requirements.txt

# Docker Compose mounts the repository here, so the notebook can find
# docker-compose.yml and writes its figures back into notebooks/figures/.
WORKDIR /opt/project

EXPOSE 8888
# No token: the port is published on 127.0.0.1 only (see docker-compose.yml).
CMD ["jupyter", "lab", "--ip=0.0.0.0", "--port=8888", "--no-browser", "--allow-root", \
     "--ServerApp.token=", "--ServerApp.password=", "--ServerApp.root_dir=/opt/project"]
