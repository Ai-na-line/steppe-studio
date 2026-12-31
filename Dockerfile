FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core fonts-linuxlibertine fonts-noto-color-emoji libraqm0 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# Карта глубины для живых кадров: Depth Anything V2 Small, лицензия Apache 2.0, 27 МБ, версия закреплена и сверяется
RUN mkdir -p /opt/models && python -c "import urllib.request as u; u.urlretrieve('https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/4472b7362082ad9968fee890ca0f1e5aca36b93d/onnx/model_quantized.onnx','/opt/models/depth.onnx')" && echo "fcf51f1b230362b28690bb9d1809bf0431f29cad20534e3f589bd7285547f20d  /opt/models/depth.onnx" | sha256sum -c -
# Вырезание героев для Shorts: ormbg, лицензия Apache 2.0, 176 МБ, версия закреплена и сверяется
RUN python -c "import urllib.request as u; u.urlretrieve('https://huggingface.co/schirrmacher/ormbg/resolve/6253b318240ef7a8670017b88d242f9f87f5abeb/ormbg.onnx','/opt/models/cutout.onnx')" && echo "89b47dd4fa46a76e91b06affeb5ec7881894a27792e41f7dfaf69987653f31d3  /opt/models/cutout.onnx" | sha256sum -c -
# Диктор: Kokoro v1.0, лицензия Apache 2.0, 354 МБ, версия закреплена и сверяется
RUN python -c "import urllib.request as u; b='https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/'; u.urlretrieve(b+'kokoro-v1.0.onnx','/opt/models/kokoro.onnx'); u.urlretrieve(b+'voices-v1.0.bin','/opt/models/kokoro-voices.bin')" && printf '%s\n' "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5  /opt/models/kokoro.onnx" "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d  /opt/models/kokoro-voices.bin" | sha256sum -c -
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV DATA_DIR=/data
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080}"]
