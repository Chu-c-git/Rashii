# 釘選修補版本：Node 26 需 >= 26.12.1（安全性修補）
FROM node:26.12.1-slim

WORKDIR /app

COPY package.json package-lock.json ./
# npm ci：嚴格依 package-lock.json 安裝，避免建置時拉到未審查的新版套件
RUN npm ci

COPY . .

EXPOSE 4000
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
