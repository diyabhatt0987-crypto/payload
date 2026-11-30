FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates dbus-x11 fonts-dejavu-core fonts-noto-core \
        libtk-img netsurf-gtk python3-tk python3-venv tigervnc-standalone-server \
        xauth xdg-utils xfce4 xfce4-session xfonts-base xvfb \
    && rm -rf /var/lib/apt/lists/*

ENV PATH="/opt/payloadlab/bin:${PATH}"
COPY requirements.txt /tmp/payloadlab-requirements.txt
RUN python3 -m venv /opt/payloadlab \
    && pip install --no-cache-dir -r /tmp/payloadlab-requirements.txt \
        "jupyterlab>=4,<5" "notebook>=7,<8" "jupyterhub>=4,<6" \
        jupyter-remote-desktop-proxy==3.0.1

RUN useradd --create-home --uid 1000 jovyan
ENV HOME=/home/jovyan
WORKDIR /home/jovyan
COPY --chown=jovyan:jovyan . .
COPY .binder/payloadlab.desktop /etc/xdg/autostart/payloadlab.desktop
COPY .binder/payloadlab.desktop /usr/local/share/applications/payloadlab.desktop
USER jovyan
RUN xvfb-run -a -s "-screen 0 1440x900x24" python .binder/check_desktop.py
CMD ["jupyter", "lab", "--ip=0.0.0.0", "--port=8888", "--no-browser"]
