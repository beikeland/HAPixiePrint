#!/bin/sh
mkdir -p /config/fonts /data/libpostal
cat > /etc/fonts/local.conf <<'XML'
<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig><dir>/config/fonts</dir></fontconfig>
XML
fc-cache -f >/dev/null 2>&1
export CONFIG_DIR=/config DATA_DIR=/data
exec uvicorn server:app --host 0.0.0.0 --port 8099 --proxy-headers
