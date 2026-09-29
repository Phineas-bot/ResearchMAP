FROM node:24-alpine AS build

WORKDIR /app
RUN corepack enable
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
# Optional institution branding, read by Vite at build time (docs/design/ui-system.md).
ARG VITE_INSTITUTION_NAME=""
ARG VITE_INSTITUTION_LOGO_URL=""
ARG VITE_INSTITUTION_ACCENT=""
RUN pnpm build

FROM nginxinc/nginx-unprivileged:1.28-alpine AS runtime
# The upload body limit at the proxy: SUBMISSION_MAX_BYTES plus 1 MB for the multipart
# envelope. The entrypoint writes the configuration from this template at start.
ENV SUBMISSION_PROXY_MAX_BODY=51m
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
