FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg nodejs libfluidsynth3 timgm6mb-soundfont fonts-dejavu-core fonts-linuxlibertine fonts-noto-color-emoji libraqm0 g++ && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN g++ -O3 -fopenmp -shared -fPIC races/neon.cpp -o races/neon.so
RUN g++ -O3 -shared -fPIC shorts/depth.cpp -o shorts/depth.so
ENV DATA_DIR=/data
EXPOSE 8080
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080}"]
