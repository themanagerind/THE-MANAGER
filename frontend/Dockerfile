# Production image — builds the Vite PWA bundle, then serves it with
# nginx (see nginx.conf for the reverse-proxy wiring this app's own
# relative API baseURL depends on — src/api/client.ts, vite.config.ts).
FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Vite bakes VITE_* values into the JS bundle at build time — nginx can't
# supply them later at runtime. .dockerignore keeps frontend/.env out of
# this build, so they have to come in as build args instead (Railway
# passes a service variable of the same name automatically once it is
# declared as an ARG; docker-compose.prod.yml passes them via build.args).
# Both are optional — left empty, push subscription / the Shop Now button
# simply stay off, same as an unset value in local dev.
ARG VITE_WEB_PUSH_VAPID_PUBLIC_KEY=
ARG VITE_SHOWCASE_BASE_URL=
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
# Opts into the official image's own /docker-entrypoint.d/
# 15-local-resolvers.envsh — that script is a no-op unless this exact
# var is set to something non-empty (see its source: `[ "${NGINX_
# ENTRYPOINT_LOCAL_RESOLVERS:-}" ] || return 0`). Once it runs, it
# exports a DIFFERENT var, NGINX_LOCAL_RESOLVERS, which is what
# nginx.conf actually references.
ENV NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
ENV BACKEND_UPSTREAM_URL=http://backend.railway.internal:8000
# Deployed as a *.template* (not straight to conf.d/) so the official
# image's own entrypoint runs envsubst on it — nginx.conf references
# ${NGINX_LOCAL_RESOLVERS}, which only that step fills in. envsubst
# here only ever touches names that are actual env vars, so nginx's own
# $variables ($host, $uri, etc.) in the file are untouched.
COPY nginx.conf /etc/nginx/templates/default.conf.template
EXPOSE 80
