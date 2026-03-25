FROM node:18-slim

RUN npm install -g ethercalc

EXPOSE 8000

CMD ["ethercalc", "--host", "0.0.0.0"]
