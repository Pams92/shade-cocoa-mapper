FROM python:3.11-slim

# libexpat1 is needed by rasterio's bundled GDAL
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt pyproject.toml README.md LICENSE ./
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
RUN pip install --no-cache-dir --no-deps .

# Let the container run as any user, so that outputs belong to you
ENV HOME=/tmp MPLCONFIGDIR=/tmp/matplotlib
WORKDIR /project
EXPOSE 8888
CMD ["cocoa-mapper", "run"]
