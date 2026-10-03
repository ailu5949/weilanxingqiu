# 授权服务。服务很小，多阶段构建不必要。
FROM python:3.11-slim
WORKDIR /srv

COPY license_server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# license_protocol 必须一起拷进来——客户端与服务端共享**同一份**序列化，
# 差一个字节签名就永远验不过，而两边打印出来的数据肉眼一模一样。
COPY license_protocol /srv/license_protocol
COPY license_server/app /srv/app
COPY license_server/tools /srv/tools
# IP → 地区的离线库（只给统计用，`app/region.py`）。进版本库、随镜像走，不在构建时
# 现下载——大陆服务器拉 GitHub 经常失败。
COPY license_server/ipdb /srv/ipdb

# **必须 --factory。** `app.main` 里没有模块层的 `app` 对象，那是有意的
# （import 这个模块就会连库、读私钥）；写成 `app.main:app` 会直接
# `AttributeError: module 'app.main' has no attribute 'app'`，容器起不来。
# **必须信任 Caddy 转发来的 `X-Forwarded-For`**：不然 `request.client.host` 永远是
# Caddy 容器的内网地址，库里每一条 IP 都一样。信任全部来源是安全的——8000 端口
# 不对外，能连到它的只有 Caddy。
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
