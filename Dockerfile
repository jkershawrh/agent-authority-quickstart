FROM registry.access.redhat.com/ubi9/python-312:9.6

WORKDIR /app
COPY src/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src/authority.py src/authority.yaml ./

USER 1001
EXPOSE 8080
ENV AUTHORITY_CONFIG=/app/authority.yaml
CMD ["python3", "-u", "authority.py"]
