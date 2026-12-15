FROM python:3.13-slim
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY api/pyproject.toml ./
RUN python -c "import tomllib; d=tomllib.load(open('pyproject.toml','rb'))['tool']['poetry']['dependencies'];print(*[k+('[standard]' if k=='uvicorn' else '')+(v if isinstance(v,str) else v['version']).replace('^','>=') for k,v in d.items() if k!='python'],sep=chr(10))" > requirements.txt && pip install --no-cache-dir -r requirements.txt
COPY api ./api
CMD ["python","-m","uvicorn","api.main:app","--host","0.0.0.0","--port","8001"]
