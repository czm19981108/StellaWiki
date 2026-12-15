FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci --legacy-peer-deps --no-audit --no-fund
COPY next.config.ts tsconfig.json tailwind.config.js postcss.config.mjs ./
COPY src ./src
COPY public ./public
ENV SERVER_BASE_URL=http://deepwiki-api:8001 NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS=--max-old-space-size=4096
# Keep Next's CSS handling. The upstream vendor chunk override emits CSS as script tags.
RUN sed -i '/config\.optimization = {/,/return config;/{ /return config;/!d; }' next.config.ts && npm run build
FROM node:22-alpine
WORKDIR /app
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public
ENV HOSTNAME=0.0.0.0 SERVER_BASE_URL=http://deepwiki-api:8001
CMD ["node","server.js"]
