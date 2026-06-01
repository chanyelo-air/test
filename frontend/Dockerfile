# syntax=docker/dockerfile:1
# 国内加速：docker build --build-arg NPM_REGISTRY=https://registry.npmmirror.com -t opsplatform-frontend:latest ./frontend

ARG NPM_REGISTRY=https://registry.npmjs.org

FROM node:20-alpine AS builder

ARG NPM_REGISTRY
WORKDIR /app

COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --registry="${NPM_REGISTRY}"

COPY . .
RUN npm run build


FROM nginx:1.27-alpine AS runtime

RUN apk add --no-cache curl \
    && rm -rf /var/cache/apk/*

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1/health || exit 1

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
