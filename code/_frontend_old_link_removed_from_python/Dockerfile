FROM node:20-alpine AS build

WORKDIR /app
ARG VITE_APP_BACKEND_API_URL=http://localhost:3000
ARG VITE_APP_ONLYOFFICE_URL=http://localhost:8088/
ENV VITE_APP_BACKEND_API_URL=$VITE_APP_BACKEND_API_URL
ENV VITE_APP_ONLYOFFICE_URL=$VITE_APP_ONLYOFFICE_URL

COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
