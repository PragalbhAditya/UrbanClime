FROM node:26-slim AS build
WORKDIR /src
RUN npm install -g pnpm@10.34.5
COPY apps/web/package.json apps/web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY apps/web ./
RUN pnpm build

FROM nginx:1.31-alpine
ENV MAP_IMAGERY_ORIGIN="" TRUSTED_PROXY=127.0.0.1 NGINX_ENVSUBST_FILTER="^(MAP|TRUSTED)_"
COPY infrastructure/nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist /usr/share/nginx/html
