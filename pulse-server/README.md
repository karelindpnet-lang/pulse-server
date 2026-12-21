# Пульс — сервер онлайн-мессенджера

Онлайн-версия мессенджера «Пульс»: аккаунты, список людей, личные чаты
в реальном времени (WebSocket), история сообщений в базе SQLite.

## Что внутри

- main.py — сервер (Python, FastAPI + WebSocket)
- static/index.html — интерфейс мессенджера
- requirements.txt — зависимости
- render.yaml — конфигурация для бесплатного хостинга Render

## Запуск на своём компьютере

    python -m venv .venv
    .venv\Scripts\activate        (Windows)
    pip install -r requirements.txt
    uvicorn main:app --reload

Открыть http://127.0.0.1:8000

## Выкладка на Render

1. Создайте репозиторий на GitHub и загрузите туда все файлы проекта
   (main.py, папку static, requirements.txt, render.yaml).
2. На render.com: New + -> Web Service -> подключите GitHub-репозиторий.
3. Render сам прочитает render.yaml. Проверьте:
   - Runtime: Python
   - Build: pip install -r requirements.txt
   - Start: uvicorn main:app --host 0.0.0.0 --port $PORT
4. Нажмите Create Web Service — через пару минут сайт откроется по адресу
   вида https://<имя>.onrender.com

Важно: на бесплатном тарифе Render база данных (pulse.db) живёт, пока
сервис не пересоздают; при новом деплое история может сброситься.
