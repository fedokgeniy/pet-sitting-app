# Pet-Sitting App — Монорепо

Монорепо для запуска всех микросервисов pet-sitting через Docker Compose.

## Структура

```
pet-sitting-app/
├── docker-compose.yml
├── .env.example          ← шаблон переменных окружения
├── .env                  ← твои реальные секреты (не коммитится)
├── README.md
└── services/             ← клонируются вручную (см. ниже)
    ├── sitter-service/
    ├── booking-service/
    └── feedback-service/
```

## Быстрый старт

### 1. Клонировать монорепо и сервисы

```bash
git clone https://github.com/fedokgeniy/pet-sitting-app
cd pet-sitting-app

mkdir -p services
git clone https://github.com/fedokgeniy/pet-sitting-sitter-service   services/sitter-service
git clone https://github.com/fedokgeniy/pet-sitting-booking-service  services/booking-service
git clone https://github.com/fedokgeniy/pet-sitting-feedback-service services/feedback-service
```

### 2. Настроить переменные окружения

```bash
cp .env.example .env
# Открой .env и заполни реальными значениями Azure SQL и Service Bus
```

### 3. Запустить все сервисы

```bash
docker compose up --build
```

### 4. Swagger UI

| Сервис           | URL                           |
|------------------|-------------------------------|
| Sitter Service   | http://localhost:8001/docs    |
| Booking Service  | http://localhost:8002/docs    |
| Feedback Service | http://localhost:8003/docs    |

### 5. Health-check

```bash
curl http://localhost:8001/health
curl http://localhost:8002/health
curl http://localhost:8003/health
```

## Запуск тестов (по отдельному сервису)

```bash
cd services/sitter-service
pip install -r requirements.txt pytest httpx
pytest tests/ -v
```

## Остановка

```bash
docker compose down
```
