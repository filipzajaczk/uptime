# Panel Uptime (F7): statyczne pliki w nginx, ruch /api idzie do backendu.
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.29-alpine
# Obraz nginx podstawia BACKEND_URL w szablonie przy starcie kontenera.
ENV BACKEND_URL=http://backend:8000
# Obraz wpisuje serwery DNS z /etc/resolv.conf kontenera do NGINX_LOCAL_RESOLVERS (resolver w szablonie).
ENV NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
# Pliki z playbooka mają prawa 0640, a procesy nginx nie działają jako root.
RUN chmod -R a+rX /usr/share/nginx/html /etc/nginx/templates
EXPOSE 80
