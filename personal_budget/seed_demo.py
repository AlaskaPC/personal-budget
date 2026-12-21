"""Отдельная идемпотентная команда загрузки учебных данных."""

from app import app
from budget import db


def main() -> None:
    with app.app_context():
        loaded = db.load_demo_data()
        status = db.demo_status()
        if loaded:
            print("Учебные демонстрационные данные загружены.")
        else:
            print("Демонстрационные данные уже загружались; повторно записи не добавлены.")
        print(f"Категорий в справочнике: {status['categories']}")
        print(f"Демонстрационных операций: {status['operations']}")
        print(f"Бюджетов в базе: {status['budgets']}")
        print("Все примеры вымышленные и предназначены для проверки проекта.")


if __name__ == "__main__":
    main()
