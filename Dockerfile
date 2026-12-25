FROM python:3.13-slim
COPY packages/server /src
RUN pip install --no-cache-dir /src && rm -r /src \
    && useradd --create-home pytn && install -d -o pytn /data
USER pytn
ENV PYTN_DB=/data/pytn.db
VOLUME /data
EXPOSE 8000
HEALTHCHECK CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/healthz')"]
ENTRYPOINT ["pytn-server"]
CMD ["serve", "--host", "0.0.0.0"]
